"""chat runtime —— 通用对话外壳（runtime/harness 是更高抽象，能力是可插的 /-workflow）。

三层关系（工程规范 §13）：
- **runtime（本文件）**：会话 + 工作区 VFS + skill 挂载/拉起 + 能力工具注入。**不绑定任何
  领域，也不绑定任何能力**——不挂能力时就是普通对话 agent（日常对话即默认态）。
- **能力（capability）**：如 grounded-writing——一组带前缀的工具（`gw_*`）+ 能力 SKILL.md
  （policy）。经 `CAPABILITY_TOOLSETS` 注册，按 `capabilities=[...]` 列表注入会话。
  调用形态：`/<能力> @<plugin> <需求>`（约定写在薄 runtime 系统提示里）。
- **plugin（领域）**：挂在 skills 目录下的 skill-set；能力工具以 plugin 名为参数动态消费
  ——**会话不绑死单 plugin**，挂进 /skills 即可被拉起。

意图理解（自然语言→scope）发生在对话层、按 plugin SKILL.md 的维度说明做；
能力层只接 scope dict（grounded_brief.validate_scope 校验）。
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from langchain_core.tools import tool

from agentic_studio import prompts
from agentic_studio.infra.llm import get_chat_model
from agentic_studio.workflows import grounded_brief as gb

# ───────────────────────── runtime 级工具（skill 挂载/拉起）─────────────────────────


def make_runtime_tools(skills_root: str) -> list:
    """list_skills / launch_skill：人把 skill 放进 skills 目录 = 挂载；agent 按需拉起。"""
    root = Path(skills_root)

    @tool
    def list_skills() -> str:
        """列出已挂载、可拉起的 skill（能力与领域 plugin；名称+简介）。"""
        rows = []
        for d in sorted(root.iterdir()):
            f = d / "SKILL.md"
            if not f.is_file():
                continue
            desc = kind = ""
            for ln in f.read_text(encoding="utf-8").splitlines():
                if ln.startswith("description:"):
                    desc = ln.split(":", 1)[1].strip()
                elif ln.startswith("kind:"):
                    kind = ln.split(":", 1)[1].strip()
            rows.append(f"- {d.name}（{kind or 'skill'}）：{desc}")
        return "已挂载 skill：\n" + "\n".join(rows)

    @tool
    def launch_skill(name: str) -> str:
        """拉起（加载）一个已挂载的 skill：返回其 SKILL.md 全文作为后续操作的指引。"""
        f = root / name / "SKILL.md"
        if not f.is_file():
            return f"无此 skill：{name}。可先调 list_skills 查看可用 skill。"
        return f"已拉起 skill「{name}」，按以下指引执行：\n\n{f.read_text(encoding='utf-8')}"

    return [list_skills, launch_skill]


# ───────────────────────── grounded-writing 能力工具集 ─────────────────────────


def make_grounded_write_tools(
    skills_root: str, workspace: str, model_spec: str, closers: list[Callable[[], None]]
) -> list:
    """gw_* 工具：以 plugin 名为参数（会话不绑死单 plugin）。

    每个 plugin 的 ProviderSet 按需构建并缓存（DSN 经 datasource.yaml 的 dsn_env 注入），
    其 close 注册进会话 closers。verifier 全程在环（保真不是可选项）。
    """
    root = Path(skills_root)
    _cache: dict[str, dict] = {}
    _verifier: list[Any] = []
    _last: dict[str, str] = {}  # 幂等：plugin → 上次生成的 scope 签名

    def _verifier_get() -> Any:
        if not _verifier:
            from agentic_studio.infra.research.verify import Verifier

            _verifier.append(Verifier(model_spec))
        return _verifier[0]

    def _plugin(name: str) -> dict:
        if name in _cache:
            return _cache[name]
        d = root / name
        if not (d / "outline.yaml").is_file():
            avail = [p.parent.name for p in root.glob("*/outline.yaml")]
            raise ValueError(
                f"无此领域 plugin：{name}。可用：{', '.join(avail) or '（无）'}（gw_plugins 可查）"
            )
        pset = gb.build_provider_set(d)
        closers.append(pset.close)
        _cache[name] = {"dir": str(d), "pset": pset, "plugin": gb.load_plugin(d)}
        return _cache[name]

    def _scope_dict(scope: Any) -> dict:
        if scope is None:
            return {}
        if isinstance(scope, str):
            scope = json.loads(scope or "{}")
        if not isinstance(scope, dict):
            raise ValueError("scope 须为 JSON 对象（dict）")
        return scope

    @tool
    def gw_plugins() -> str:
        """列出已挂载的 grounded-writing 领域 plugin（名称+简介）。"""
        rows = []
        for f in sorted(root.glob("*/outline.yaml")):
            d = f.parent
            desc = ""
            sk = d / "SKILL.md"
            if sk.is_file():
                for ln in sk.read_text(encoding="utf-8").splitlines():
                    if ln.startswith("description:"):
                        desc = ln.split(":", 1)[1].strip()
                        break
            rows.append(f"- {d.name}：{desc}")
        return "已挂载领域 plugin：\n" + ("\n".join(rows) or "（无）")

    @tool
    def gw_scope_schema(plugin: str) -> str:
        """查某 plugin 声明的 scope 维度（参数/类型/默认/说明）与可选章节。意图解析前调用。"""
        p = _plugin(plugin)["plugin"]
        schema = (p["outline"].get("scope") or {}).get("params") or {}
        lines = [f"plugin「{plugin}」的 scope 维度："]
        for name, spec in schema.items():
            lines.append(
                f"- {name}（{spec.get('type', 'str')}，默认 {spec.get('default')!r}）："
                f"{spec.get('desc', '')}"
            )
        lines.append("- sections（list，能力级保留键）：只写哪些顶层章节")
        lines.append("顶层章节：" + "；".join(
            f"{s.get('id')} {s.get('title')}" for s in p["outline"].get("sections", [])
        ))
        return "\n".join(lines)

    @tool
    def gw_availability(plugin: str) -> str:
        """查某 plugin 数据源**实际覆盖**哪些对象/层级/年份。不确定能不能做时先调它，诚实第一。"""
        return _plugin(plugin)["pset"].availability()

    @tool
    def gw_generate(plugin: str, scope: dict | None = None) -> str:
        """按 scope 生成全篇（grounded-write）。scope 是 JSON 对象，键见 gw_scope_schema。
        产物落工作区：/manuscript.md、/evidence/、/judgment_queue.md。返回摘要+正文。"""
        info = _plugin(plugin)
        sd = _scope_dict(scope)
        sig = json.dumps(sd, ensure_ascii=False, sort_keys=True)
        if _last.get(plugin) == sig and (Path(workspace) / "manuscript.md").exists():
            body = (Path(workspace) / "manuscript.md").read_text(encoding="utf-8")
            return (
                "该 scope 的简报**已生成过**（不重复生成）。正文如下，汇报只能引用其中数字：\n\n"
                + body
            )
        try:
            res = gb.run_brief(
                info["dir"], model_spec, workspace,
                scope=sd, provider_set=info["pset"], verifier=_verifier_get(),
            )
        except ValueError as e:
            return f"无法生成：{e}"
        _last[plugin] = sig
        gaps = "；".join(res["gaps"]) if res["gaps"] else "无"
        skipped = "、".join(res["skipped"]) if res["skipped"] else "无"
        body = Path(res["manuscript_path"]).read_text(encoding="utf-8")
        return (
            f"已生成。范围：{res['scope']}；{res['sections']} 节（跳过：{skipped}），"
            f"证据 {res['evidence']} 条，判断队列 {res['judgment_items']} 项；数据缺口：{gaps}\n"
            f"正文已写入工作区 /manuscript.md。\n\n"
            "【以下是简报正文。向用户汇报时只能引用此正文中的内容与数字，"
            "严禁改写、四舍五入或编造任何数字；如需概述也必须忠于下文】\n"
            f"{body}"
        )

    @tool
    def gw_revise(plugin: str, section_id: str, instruction: str) -> str:
        """单节修订：按指令重取证据并重写该节（如"3.1 突出建设占用对比"），整篇自动重装配。
        不要为局部改动重跑 gw_generate。"""
        info = _plugin(plugin)
        try:
            res = gb.revise_section(
                info["dir"], workspace, section_id, instruction, model_spec,
                provider_set=info["pset"], verifier=_verifier_get(),
            )
        except ValueError as e:
            return f"无法修订：{e}"
        if not res.get("ok"):
            return res.get("message", "修订失败")
        return (
            f"已修订节 {res['section']}（{res['word_count']} 字，"
            f"未着地数字 {res['ungrounded_numbers']} 个，新判断项 {res['judgment_items']}）。\n"
            "【修订后该节正文如下，汇报只能引用其中数字】\n"
            f"{res['text']}"
        )

    @tool
    def gw_judgments() -> str:
        """查看判断队列（待人裁决的高杠杆项，按杠杆降序）。生成/修订后主动调用并向用户呈报。"""
        rows = gb.load_queue(workspace)
        if not rows:
            return "判断队列为空（无待裁决项）。"
        return "待裁决判断项：\n" + "\n".join(
            f"- id={d['id']} [{d['type']} L{d['leverage']}] ({d['ref']}) {d['detail']}"
            f" → 建议：{d['suggested_action']}"
            for d in rows
        )

    @tool
    def gw_resolve_judgment(item_id: str, resolution: str, note: str = "") -> str:
        """处置一条判断项：resolution = resolved（已按裁决处理）或 dismissed（用户决定忽略）。
        只在用户明确裁决后调用，并在 note 里记下裁决内容。"""
        try:
            hit = gb.set_judgment_status(workspace, item_id, resolution, note)
        except ValueError as e:
            return f"处置失败：{e}"
        return f"已处置 {hit['id']} → {resolution}（{note or '无备注'}）"

    return [gw_plugins, gw_scope_schema, gw_availability, gw_generate, gw_revise,
            gw_judgments, gw_resolve_judgment]


# 能力注册表：能力名 → 工具工厂（skills_root, workspace, model_spec, closers) -> tools
CAPABILITY_TOOLSETS: dict[str, Callable[[str, str, str, list], list]] = {
    "grounded-writing": make_grounded_write_tools,
}


def _build_tools(
    skills_root: str, workspace: str, model_spec: str, capabilities: tuple[str, ...] | list[str]
) -> tuple[list, list[Callable[[], None]]]:
    closers: list[Callable[[], None]] = []
    tools = make_runtime_tools(skills_root)
    for cap in capabilities:
        if cap not in CAPABILITY_TOOLSETS:
            raise ValueError(
                f"未注册的能力：{cap}。已注册：{', '.join(CAPABILITY_TOOLSETS)}"
            )
        tools += CAPABILITY_TOOLSETS[cap](skills_root, workspace, model_spec, closers)
    return tools, closers


# ───────────────────────── 两种会话外壳 ─────────────────────────


def build_react_agent(
    workspace: str,
    model_spec: str,
    *,
    skills_root: str,
    capabilities: tuple[str, ...] | list[str] = ("grounded-writing",),
    checkpointer: Any = None,
) -> Any:
    """裸 langgraph 外壳（无 VFS；轻、便宜，验证意图→执行用）。系统提示=薄 runtime 约定。"""
    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.prebuilt import create_react_agent

    tools, _closers = _build_tools(skills_root, workspace, model_spec, capabilities)
    return create_react_agent(
        get_chat_model(model_spec, temperature=0),
        tools,
        prompt=prompts.load("runtime_sys"),
        checkpointer=checkpointer or MemorySaver(),
    )


def build_chat_session(
    workspace_root: str,
    model_spec: str,
    *,
    skills_root: str,
    capabilities: tuple[str, ...] | list[str] = ("grounded-writing",),
    corpus_dir: str | None = None,
    session_id: str = "chat",
) -> Any:
    """统一 workspace 会话（DeepAgentsSession + Mirage VFS），**不绑死任何 plugin**。

    - 薄系统提示（runtime 约定）；能力 policy 经 /skills 的 SKILL.md 按需拉起。
    - /skills 挂 skills_root（能力 + plugin 同处）；/corpus 可选只读参考文档。
    - 持久线程态：SqliteSaver 落 workspace/.thread.sqlite，同 session_id 跨进程续跑。
    - **allow_exec=False**：写作会话不给命令执行（防经子进程读 env/DSN 绕过安全中介）。
    """
    import sqlite3

    from langgraph.checkpoint.sqlite import SqliteSaver

    from agentic_studio.infra.deepagents_engine import DeepAgentsSession
    from agentic_studio.infra.session_registry import write_session_meta

    tools, closers = _build_tools(skills_root, workspace_root, model_spec, capabilities)
    mounts = {"/skills": str(skills_root)}
    if corpus_dir:
        mounts["/corpus"] = corpus_dir
    Path(workspace_root).mkdir(parents=True, exist_ok=True)
    write_session_meta(workspace_root, session_id, plugin=",".join(capabilities))
    conn = sqlite3.connect(str(Path(workspace_root) / ".thread.sqlite"), check_same_thread=False)
    return DeepAgentsSession(
        session_id=session_id,
        workspace_root=workspace_root,
        model=model_spec,
        tools=tools,
        system_prompt=prompts.load("runtime_sys"),
        skills_mounts=mounts,
        checkpointer=SqliteSaver(conn),
        allow_exec=False,
        closers=closers,
    )
