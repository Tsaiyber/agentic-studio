"""CLI 入口。子命令：
- info / chat（debug 入口）/ research（DeepResearch，gen 家族）
- repl（本地交互式多轮对话：codex 式常驻会话、流式、工具可见、可续跑）
- swarm（动态多 agent：coordinator 可 spawn 子 agent 协作，软中断通信 + 共享 plan）
- write（通用 runtime 对话单发：/能力 @plugin 约定，--session 续跑）
- brief（grounded-write 一次性驱动：plugin + scope JSON）
- sessions（列举持久会话）"""

from __future__ import annotations

import os
import sys
import uuid
import warnings
from pathlib import Path
from urllib.parse import urlparse

import typer
from dotenv import load_dotenv
from rich import print as rprint
from rich.console import Console

# 静音 deepagents 0.6.7 调 Mirage backend 旧方法 `ls_info` 的弃用告警（每次 ls 刷屏）。
# 根因见 §11.5 支线 F：deepagents 0.7.0 改名 ls，Mirage 仍用 ls_info；已 pin <0.7。
try:
    from langchain_core._api import LangChainDeprecationWarning

    warnings.filterwarnings("ignore", category=LangChainDeprecationWarning)
except Exception:
    warnings.filterwarnings("ignore", message=r".*ls_info.*")

# Windows 控制台常为 gbk：模型输出可能含 emoji（如 ✅）导致 UnicodeEncodeError 崩溃。
# 保持原编码（中文照常显示），仅把编不了的字符替换为占位符而非崩溃。
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(errors="replace")  # type: ignore[union-attr]
    except Exception:
        pass

app = typer.Typer(
    add_completion=False, help="agentic-studio: workspace-based agent runtime（chat / research）"
)


@app.command()
def info() -> None:
    """打印版本与已就绪的核心契约（冒烟用）。"""
    from agentic_studio import __version__
    from agentic_studio.core import IndexEntry, Session, TaskSpec  # noqa: F401

    rprint(f"[bold green]agentic-studio[/] v{__version__}")
    rprint("core ready: TaskSpec / IndexEntry / Session / Turn / UnitManifest")


def _parse_db_specs(items: list[str]) -> list[tuple[str, str]]:
    """把 --db 的取值解析成 [(alias, dsn)]。支持 'alias=DSN' 或纯 DSN（别名取库名）。"""
    specs: list[tuple[str, str]] = []
    for raw in items:
        raw = raw.strip()
        if not raw:
            continue
        # 仅当 '=' 出现在 '://' 之前才当 alias=DSN，避免误吃 DSN 查询参数里的 '='
        if "://" in raw and "=" in raw.split("://", 1)[0]:
            alias, dsn = raw.split("=", 1)
            alias = alias.strip()
        else:
            dsn = raw
            alias = urlparse(dsn).path.lstrip("/") or f"db{len(specs) + 1}"
        specs.append((alias, dsn))
    return specs


def _db_system_prompt(specs: list[tuple[str, str]]) -> str:
    """多库交互规范：读结构优先 → 抽样 → run_sql；禁 python open。"""
    lines = [f"本会话已连接 {len(specs)} 个只读 Postgres（VFS 挂在 /db/<别名>）："]
    lines += [f"  - {alias} → /db/{alias}" for alias, _ in specs]
    lines += [
        "",
        "与数据库交互的规范：",
        "1) 先用 list_databases 工具确认有哪些库。",
        "2) 读结构（务必先做）：cat /db/<别名>/database.json 看跨表外键；"
        "cat /db/<别名>/public/tables/<表>/schema.json 看列/类型/主外键。",
        "3) 看几行样例：head /db/<别名>/public/tables/<表>/rows.jsonl（会下推成 SQL，便宜）。",
        "4) JOIN / 聚合 / 跨表过滤：用 run_sql(database=<别名>, sql=...)（只读，自动加 LIMIT）；"
        "写 SQL 前必须已读过相关表的 schema.json，避免列名/连接键猜错。",
        "5) 禁止用 Python open('/db/...') / os.listdir 读库——那是真实子进程，看不见 VFS。",
        "6) 别整表遍历：先用聚合或更紧的 WHERE 缩小范围。",
    ]
    return "\n".join(lines)


def _require_model_key(model: str) -> None:
    """校验所选模型 provider 的 API key 已在环境里，否则报错退出。"""
    provider = model.split(":", 1)[0]
    key_env = {
        "deepseek": "DEEPSEEK_API_KEY",
        "anthropic": "ANTHROPIC_API_KEY",
        "openai": "OPENAI_API_KEY",
    }.get(provider)
    if key_env and not os.environ.get(key_env):
        rprint(f"[red]{key_env} 未设置[/] —— 在 agentic-studio/.env 里填（见 .env.example）")
        raise typer.Exit(1)


# 工具参数预览上限：大代码块（run_python/render_chart）会刷屏，截断到看得清意图即可。
_ARG_PREVIEW = 240
# markup=False 防工具参数里的 '[' 被 rich 当标记吃掉；soft_wrap 防流式增量被硬折行。
_CON = Console(soft_wrap=True, highlight=False, markup=False)


def _show_thinking() -> bool:
    """思考默认外露（AS_SHOW_THINKING=0/off 可关显示；关生成用 AS_EFFORT=off）。"""
    return (os.environ.get("AS_SHOW_THINKING") or "").strip().lower() not in (
        "0", "off", "no", "false"
    )


def _print_events(sess, message: str) -> None:
    """流式打印一个会话的事件直到 agent_end（**不关闭**会话，供 REPL 多轮复用）。

    四条流分开渲染、互不混淆：思考（dim，💭 起头）/ 工具名 / 工具参数增量（dim，截断）/ 正文。
    工具参数是**流式**的——工具执行期间就能看到它要干什么，不必等 tool_end。
    """
    show_think = _show_thinking()
    thinking = False   # 是否正处在一段思考里（用于收尾补换行）
    shown = 0          # 本次工具调用已打印的参数字符数

    for ev in sess.prompt(message):
        if ev.type == "reasoning_delta":
            if show_think:
                if not thinking:
                    _CON.print("\n💭 ", style="dim", end="")
                    thinking = True
                _CON.print(ev.text, style="dim", end="")
            continue
        if thinking:  # 思考段结束，补个换行再走正文/工具
            print()
            thinking = False
        if ev.type == "text_delta":
            print(ev.text, end="", flush=True)
        elif ev.type == "tool_start":
            shown = 0
            # 用 _CON（markup=False）而非 rprint：'[tool> x]' 会被 rich 当标记吃掉，工具名就没了
            _CON.print(f"\n[tool> {ev.tool_name}] ", style="cyan", end="")
        elif ev.type == "tool_args":
            if shown < _ARG_PREVIEW:
                chunk = ev.text[: _ARG_PREVIEW - shown]
                _CON.print(chunk.replace("\n", " "), style="dim", end="")
                shown += len(chunk)
                if shown >= _ARG_PREVIEW:
                    _CON.print(" …", style="dim", end="")
        elif ev.type == "tool_end":
            _CON.print(f"\n[tool< {ev.tool_name} {'ERR' if ev.is_error else 'ok'}]", style="dim")
        elif ev.type == "error":
            rprint(f"\n[red][x] {ev.text}[/]")
        elif ev.type == "agent_end":
            print()


def _stream_session(sess, message: str) -> None:
    """一次性子命令用：流式打印后关闭会话。"""
    try:
        _print_events(sess, message)
    finally:
        sess.close()


@app.command()
def chat(
    message: str = typer.Argument(..., help="发给 agent 的一句话"),
    workspace: str = typer.Option("", "--workspace", "-w", help="工作区目录（默认临时目录）"),
    model: str = typer.Option("deepseek:deepseek-v4-flash", "--model", "-m"),
    db: list[str] = typer.Option(
        None, "--db", help="可重复：'alias=DSN' 或纯 DSN（别名取库名）。每个挂为只读 /db/<alias>"
    ),
    web: bool = typer.Option(
        False, "--web/--no-web", help="联网搜索（默认关；provider 见 AS_WEB_PROVIDER）"
    ),
) -> None:
    """起一个隔离会话并发一条消息，流式打印（需 .env 里的 API key）。"""
    load_dotenv()
    _require_model_key(model)

    from agentic_studio.core import TaskSpec
    from agentic_studio.session import build_session

    sid = f"chat-{uuid.uuid4().hex[:8]}"
    # 默认工作区不放 C 盘：env AS_WORKSPACE_ROOT，否则当前目录下 .workspaces/（运行于 E: 仓库内）。
    base = os.environ.get("AS_WORKSPACE_ROOT") or str(Path.cwd() / ".workspaces")
    ws = workspace or str(Path(base) / sid)
    task = TaskSpec(task_id=sid, workspace_path=ws)
    specs = _parse_db_specs(db or [])
    sys_prompt = _db_system_prompt(specs) if specs else None
    sess = build_session(
        task, model=model, db_specs=specs, system_prompt=sys_prompt, enable_web=web
    )
    db_note = ("  db=" + ",".join(a for a, _ in specs)) if specs else ""
    web_note = "  web=on" if web else ""
    rprint(f"[dim]workspace={ws}  session={sess.session_id}  model={model}{db_note}{web_note}[/]\n")
    _stream_session(sess, message)


@app.command()
def research(
    topic: str = typer.Argument(..., help="研究主题 / 问题"),
    workspace: str = typer.Option("", "--workspace", "-w", help="工作区目录（默认临时目录）"),
    model: str = typer.Option("deepseek:deepseek-v4-flash", "--model", "-m"),
    requirements: str = typer.Option("", "--requirements", help="内容要求（指令注入：要覆盖什么）"),
    structure: str = typer.Option("", "--structure", help="结构 / outline 约束"),
    style: str = typer.Option("", "--style", help="风格要求（语气 / 术语 / 参考文档）"),
    corpus: list[str] = typer.Option(None, "--corpus", help="本地语料 VFS 路径（可重复）"),
    web: bool = typer.Option(True, "--web/--no-web", help="是否用互联网搜索（需 TAVILY_API_KEY）"),
    db: list[str] = typer.Option(
        None, "--db", help="可重复 'alias=DSN'：挂只读 /db/<alias> 作结构化来源"
    ),
) -> None:
    """DeepResearch（gen 家族）：主题 → 带引用的多节研究报告（两阶段、文件化、落工作区）。"""
    load_dotenv()
    _require_model_key(model)
    if web and not os.environ.get("TAVILY_API_KEY"):
        rprint(
            "[yellow]TAVILY_API_KEY 未设置：无 web 来源，仅用 --corpus / --db 本地来源。[/]"
        )

    from agentic_studio.core import ResearchBrief, ResearchScope, TaskSpec
    from agentic_studio.session.runner import build_workflow_session, deepresearch_opening

    sid = f"research-{uuid.uuid4().hex[:8]}"
    base = os.environ.get("AS_WORKSPACE_ROOT") or str(Path.cwd() / ".workspaces")
    ws = workspace or str(Path(base) / sid)
    brief = ResearchBrief(
        topic=topic,
        content_requirements=requirements,
        structure=structure or None,
        style_guide=style or None,
        source_scope=ResearchScope(
            vfs_includes=list(corpus or []), use_web_search=web, mcp_servers=[]
        ),
    )
    specs = _parse_db_specs(db or [])
    task = TaskSpec(
        task_id=sid,
        workflow_id="deepresearch",
        workspace_path=ws,
        inputs=brief.model_dump(),
        research_scope=brief.source_scope,
    )
    sess = build_workflow_session(task, model=model, db_specs=specs)
    db_note = ("  db=" + ",".join(a for a, _ in specs)) if specs else ""
    rprint(
        f"[dim]workspace={ws}  session={sess.session_id}  model={model}  "
        f"web={'on' if web else 'off'}{db_note}[/]\n"
    )
    _stream_session(sess, deepresearch_opening(brief))


_SKILLS_DEFAULT = str(Path(__file__).parent / "skills")


@app.command()
def write(
    message: str = typer.Argument(
        ..., help="对话消息（形如 '/grounded-writing @<plugin> 需求'，或普通聊天）"
    ),
    session: str = typer.Option(
        "studio", "--session", "-s", help="会话 id（同 id+workspace = 续跑）"
    ),
    workspace: str = typer.Option("", "--workspace", "-w", help="工作区（默认按会话 id 定位）"),
    model: str = typer.Option("deepseek:deepseek-v4-flash", "--model", "-m"),
    skills_dir: str = typer.Option(
        _SKILLS_DEFAULT, "--skills", help="skills 根目录（能力+plugin 同处）"
    ),
    corpus: str = typer.Option("", "--corpus", help="只读参考文档目录（挂 /corpus）"),
    capabilities: str = typer.Option(
        "grounded-writing", "--capabilities", "-c",
        help="挂载的能力（逗号分隔，如 grounded-writing,metric-query）",
    ),
    web: bool = typer.Option(
        False, "--web/--no-web",
        help="联网搜索（默认关；provider 见 AS_WEB_PROVIDER，默认免费 jina）",
    ),
) -> None:
    """通用 runtime 对话会话（统一 workspace；session 不绑定 plugin，能力按需拉起）。"""
    load_dotenv()
    _require_model_key(model)

    from agentic_studio.session import build_chat_session

    caps = [c.strip() for c in capabilities.split(",") if c.strip()]
    base = os.environ.get("AS_WORKSPACE_ROOT") or str(Path.cwd() / ".workspaces")
    ws = workspace or str(Path(base) / f"write-{session}")
    sess = build_chat_session(
        ws, model, skills_root=skills_dir, capabilities=caps,
        corpus_dir=corpus or None, session_id=session, enable_web=web,
    )
    web_note = "  web=on" if web else ""
    rprint(f"[dim]workspace={ws}  session={session}  model={model}  "
           f"caps={','.join(caps)}{web_note}[/]\n")
    _stream_session(sess, message)


# ───────────────────────── repl（本地交互式多轮对话）─────────────────────────

# 本地 REPL 命令（其余以 '/' 开头的输入——含 '/<能力> @plugin …'——都当消息发给 agent）。
_LOCAL_CMDS = {
    "/help", "/?", "/caps", "/sessions", "/workspace", "/ws",
    "/history", "/clear", "/exit", "/quit", "/q",
    "/resources", "/res", "/load", "/unload",
}

_REPL_HELP = """[bold]斜杠命令[/]
  /help, /?         显示本帮助
  /caps             已挂载能力 + 可见 plugin
  /resources, /res  当前已挂资源（folders/files/DB）
  /load <来源>      热加载资源（文件夹/文件/URL/git/postgres DSN）→ 下回合可见
  /unload <前缀>    热卸载（/loaded/<name> 或 /db/<alias>）
  /sessions         列举持久会话（各 workspace 的 .session.json）
  /workspace, /ws   workspace 路径与顶层产物
  /history          本会话可见对话历史（续跑后可回看）
  /clear            清屏
  /exit, /quit, /q  退出（线程态已落盘，下次同 --session 续跑）
[dim]直接输入即对话。能力调用形态：/<能力> @<plugin> <自然语言需求>
消息里 @<路径|URL|DSN> 会**本回合**热加载该资源；agent 也可自己 mount_resource。
例：/grounded-writing @cropland-spatiotemporal 写一份成都 2020-2023 耕地简报[/]"""


def _resolve_capabilities(spec: str, skills_root: str) -> tuple[list[str], list[str]]:
    """解析 --capabilities：'all'/'*'/空 → 注册表全部 capability；否则逗号分隔。

    返回 (能力名, 可见 plugin 名)，供 banner 与 /caps 展示。
    """
    from agentic_studio.core.unit import UnitKind
    from agentic_studio.workflows.chat_runtime import build_unit_registry

    reg = build_unit_registry(skills_root)
    all_caps = [m.name for m in reg.list(UnitKind.CAPABILITY)]
    plugins = [m.name for m in reg.list(UnitKind.PLUGIN)]
    spec = (spec or "").strip()
    caps = (
        all_caps if spec in ("", "all", "*")
        else [c.strip() for c in spec.split(",") if c.strip()]
    )
    return caps, plugins


def _show_workspace(ws: str) -> None:
    p = Path(ws)
    rprint(f"[bold]workspace[/] {p}")
    if not p.is_dir():
        rprint("[dim](尚无产物)[/]")
        return
    for f in sorted(p.iterdir()):
        if f.name.startswith(".") and f.name != ".session.json":
            continue  # 隐藏 .thread.sqlite 等内部文件
        tag = "/" if f.is_dir() else f"  {f.stat().st_size}B"
        rprint(f"  {f.name}{tag}")


def _handle_slash(line: str, sess, ws: str, base: str, caps: list, plugins: list) -> bool:
    """处理本地斜杠命令；返回 True 表示退出 REPL。"""
    cmd = line.split(maxsplit=1)[0].lower()
    if cmd in ("/exit", "/quit", "/q"):
        return True
    if cmd in ("/help", "/?"):
        rprint(_REPL_HELP)
    elif cmd == "/caps":
        rprint(f"[bold]已挂载能力[/]：{', '.join(caps) or '(无)'}")
        rprint(f"[bold]可见 plugin[/]：{', '.join(plugins) or '(无)'}")
    elif cmd == "/sessions":
        from agentic_studio.infra.session_registry import list_sessions

        rows = list_sessions(base)
        if not rows:
            rprint(f"[dim]{base} 下没有持久会话[/]")
        for r in rows:
            rprint(f"- [bold]{r.get('session_id')}[/]  {r.get('workspace')}  "
                   f"created={r.get('created')}")
    elif cmd in ("/workspace", "/ws"):
        _show_workspace(ws)
    elif cmd == "/history":
        hist = sess.history()
        if not hist:
            rprint("[dim](无历史)[/]")
        for m in hist:
            who = "[cyan]你[/]" if m.get("role") == "user" else "[green]agent[/]"
            rprint(f"{who}: {m.get('content', '')}")
    elif cmd == "/clear":
        os.system("cls" if os.name == "nt" else "clear")  # noqa: S605
    return False


@app.command()
def repl(
    session: str = typer.Option(
        "studio", "--session", "-s", help="会话 id（同 id+workspace = 续跑）"
    ),
    workspace: str = typer.Option("", "--workspace", "-w", help="工作区（默认按会话 id 定位）"),
    model: str = typer.Option("deepseek:deepseek-v4-flash", "--model", "-m"),
    skills_dir: str = typer.Option(
        _SKILLS_DEFAULT, "--skills", help="skills 根目录（能力+plugin 同处）"
    ),
    corpus: str = typer.Option("", "--corpus", help="只读参考文档目录（挂 /corpus）"),
    capabilities: str = typer.Option(
        "all", "--capabilities", "-c", help="挂载能力：'all'（默认）或逗号分隔名"
    ),
    web: bool = typer.Option(
        False, "--web/--no-web",
        help="联网搜索（默认关；provider 见 AS_WEB_PROVIDER，默认免费 jina）",
    ),
) -> None:
    """本地交互式 REPL（codex 式多轮对话）：常驻会话、流式、工具可见、可续跑。

    直接输入即对话；能力调用形态 `/<能力> @<plugin> <需求>`。
    本地命令：/help /caps /sessions /workspace /history /clear /exit。
    """
    load_dotenv()
    _require_model_key(model)

    from agentic_studio.core.unit import SessionSpec
    from agentic_studio.infra.sources import drain_pending, extract_sources, make_resource_tools
    from agentic_studio.session.build import build, reconfigure_session

    caps, plugins = _resolve_capabilities(capabilities, skills_dir)
    base = os.environ.get("AS_WORKSPACE_ROOT") or str(Path.cwd() / ".workspaces")
    ws = workspace or str(Path(base) / f"write-{session}")
    pending: list = []  # agent 的 mount_resource/unmount_resource 排队请求（回合间排空）
    spec = SessionSpec(session_id=session, workspace_root=ws, units=caps,
                       model=model, corpus_dir=corpus or None, enable_web=web)
    state = {"spec": spec, "sess": build(spec, skills_root=skills_dir,
                                         extra_tools=make_resource_tools(pending))}

    def _reconfig(delta: dict) -> list[str]:
        """应用资源增量：重建会话（同 id 续跑），swap 引用。返回变更前缀（空增量→不动）。"""
        if not any(delta.values()):
            return []
        state["spec"], state["sess"] = reconfigure_session(
            state["sess"], state["spec"], skills_root=skills_dir,
            extra_tools=make_resource_tools(pending), **delta,
        )
        return (list(delta.get("add_mounts", {}))
                + [f"/db/{a}" for a, _ in delta.get("add_db", [])]
                + list(delta.get("remove_mounts", []))
                + [f"/db/{a}" for a in delta.get("remove_db", [])])

    rprint("[bold green]agentic-studio REPL[/]  [dim]Ctrl-C 中断当前回合 · /exit 退出[/]")
    rprint(f"[dim]workspace={ws}  session={session}  model={model}[/]")
    rprint(f"[dim]能力={', '.join(caps) or '(无)'}  plugin={', '.join(plugins) or '(无)'}"
           f"  ·  /help 看命令[/]")
    try:
        while True:
            try:
                line = input("\n> ").strip()
            except (EOFError, KeyboardInterrupt):
                rprint("\n[dim]bye[/]")
                break
            if not line:
                continue
            cmd = line.split(maxsplit=1)[0].lower()
            if cmd in ("/resources", "/res"):
                sp = state["spec"]
                rprint(f"[bold]已挂资源[/]：mounts={list(sp.mounts) or '(无)'}  "
                       f"db={[a for a, _ in sp.db_specs] or '(无)'}")
                continue
            if cmd in ("/load", "/unload"):
                arg = line.split(maxsplit=1)[1].strip() if " " in line else ""
                if not arg:
                    rprint(f"[yellow]用法：{cmd} <来源/前缀>[/]")
                    continue
                req = ({"op": "mount", "source": arg} if cmd == "/load"
                       else {"op": "unmount", "prefix": arg})
                try:
                    ch = _reconfig(drain_pending([req], workspace_root=ws))
                    verb = "加载" if cmd == "/load" else "卸载"
                    rprint(f"[green]已{verb}：{', '.join(ch)}[/]" if ch else "[dim]无变化[/]")
                except Exception as e:  # noqa: BLE001
                    rprint(f"[red]{cmd} 失败：{type(e).__name__}: {e}[/]")
                continue
            if cmd in _LOCAL_CMDS:
                if _handle_slash(line, state["sess"], ws, base, caps, plugins):
                    break
                continue
            # 普通消息：@<来源> 提及 → 送 turn 前热加载（本回合即可见）
            srcs = extract_sources(line)
            if srcs:
                try:
                    ch = _reconfig(drain_pending(
                        [{"op": "mount", "source": s} for s in srcs], workspace_root=ws))
                    if ch:
                        rprint(f"[dim]@ 热加载：{', '.join(ch)}[/]")
                except Exception as e:  # noqa: BLE001 —— 热加载失败不阻断对话
                    rprint(f"[yellow]@ 热加载失败（忽略）：{e}[/]")
            try:
                _print_events(state["sess"], line)  # '/<能力> @plugin …' 也走这里发给 agent
            except KeyboardInterrupt:
                rprint("\n[yellow][已中断本回合][/]")
            except Exception as e:  # noqa: BLE001 —— 单回合出错不该崩掉整个 REPL
                rprint(f"\n[red][x] {type(e).__name__}: {e}[/]")
            # 回合后：agent 经 mount_resource 排队的 → 排空应用（下回合可见）
            after = _reconfig(drain_pending(pending, workspace_root=ws))
            if after:
                rprint(f"[dim]agent 挂载（下回合可见）：{', '.join(after)}[/]")
    finally:
        state["sess"].close()


@app.command()
def swarm(
    task: str = typer.Argument(..., help="给 coordinator 的任务（它可派生子 agent 协作）"),
    session: str = typer.Option("swarm", "--session", "-s", help="swarm/coordinator id"),
    model: str = typer.Option("deepseek:deepseek-v4-flash", "--model", "-m"),
    skills_dir: str = typer.Option(_SKILLS_DEFAULT, "--skills"),
    capabilities: str = typer.Option(
        "", "--capabilities", "-c", help="子 agent 挂的能力（逗号分隔；默认无）"
    ),
    max_depth: int = typer.Option(3, "--max-depth", help="spawn 树深度上限（围栏）"),
) -> None:
    """起一个动态 swarm：coordinator 收到 task，可 spawn 子 agent 协作（软中断 + 共享 plan）。"""
    load_dotenv()
    _require_model_key(model)

    from agentic_studio.infra.swarm import SwarmRuntime

    caps = tuple(c.strip() for c in capabilities.split(",") if c.strip())
    base = os.environ.get("AS_WORKSPACE_ROOT") or str(Path.cwd() / ".workspaces")
    rt = SwarmRuntime(
        base_dir=base, skills_root=skills_dir, model=model,
        capabilities=caps, max_depth=max_depth,
    )
    coord = rt.open_root(session)
    rprint(f"[dim]swarm={session}  base={base}  model={model}  max_depth={max_depth}[/]\n")
    try:
        _print_events(coord, task)            # coordinator 跑（可调 spawn_agent 等工具）
        rt.join(timeout=300)                  # 等所有 spawned 子 agent 跑完
        if coord.inbox.pending():             # 子 agent 完成报告已回 → 让 coordinator 汇总
            rprint("\n[dim]— 子 agent 报告已回，coordinator 汇总 —[/]")
            _print_events(coord, "把各子 agent 的完成报告汇总给我。")
        plan = rt.plans.get(session)
        if plan and plan.tasks:
            rprint("\n[bold]任务计划[/]")
            for t in plan.tasks.values():
                rprint(f"  {t.id}  ({t.status})  {t.scope[:50]}")  # 括号避开 rich 标记解析
    finally:
        rt.close()


@app.command()
def brief(
    plugin: str = typer.Argument(..., help="领域 plugin：skills 目录下的名字，或 plugin 目录路径"),
    scope: str = typer.Option(
        "{}", "--scope",
        help='scope JSON（键见 plugin 的 scope schema），如 \'{"regions":["成都市"]}\'',
    ),
    workspace: str = typer.Option("", "--workspace", "-w"),
    model: str = typer.Option("deepseek:deepseek-v4-flash", "--model", "-m"),
    skills_dir: str = typer.Option(_SKILLS_DEFAULT, "--skills"),
) -> None:
    """一次性跑 grounded-write 驱动器（不经对话；产物落 workspace）。"""
    import json as _json

    load_dotenv()
    _require_model_key(model)

    from agentic_studio.infra.research.verify import Verifier
    from agentic_studio.workflows.grounded_brief import run_brief

    plugin_dir = plugin if Path(plugin).is_dir() else str(Path(skills_dir) / plugin)
    base = os.environ.get("AS_WORKSPACE_ROOT") or str(Path.cwd() / ".workspaces")
    ws = workspace or str(Path(base) / f"brief-{Path(plugin_dir).name}")
    try:
        def _ev(k: str, a: dict) -> None:
            if k in ("section", "section_done"):
                rprint(f"[dim][{k}] {a}[/]")

        res = run_brief(
            plugin_dir, model, ws,
            scope=_json.loads(scope or "{}"), verifier=Verifier(model), on_event=_ev,
        )
    except (ValueError, RuntimeError) as e:
        rprint(f"[red]{e}[/]")
        raise typer.Exit(1) from e
    rprint(f"\n[bold green]完成[/] 范围：{res['scope']}  节：{res['sections']}"
           f"（跳过 {res['skipped'] or '无'}）  证据：{res['evidence']}  "
           f"判断队列：{res['judgment_items']}")
    rprint(f"manuscript: {res['manuscript_path']}")


@app.command()
def sessions(
    base: str = typer.Option(
        "", "--base", help="会话工作区根（默认 AS_WORKSPACE_ROOT 或 ./.workspaces）"
    ),
) -> None:
    """列举持久会话（各 workspace 的 .session.json）。"""
    from agentic_studio.infra.session_registry import list_sessions

    root = base or os.environ.get("AS_WORKSPACE_ROOT") or str(Path.cwd() / ".workspaces")
    rows = list_sessions(root)
    if not rows:
        rprint(f"[dim]{root} 下没有持久会话[/]")
        return
    for r in rows:
        rprint(f"- [bold]{r.get('session_id')}[/]  {r.get('workspace')}  "
               f"created={r.get('created')}  capabilities={r.get('plugin', '')}")


if __name__ == "__main__":
    app()
