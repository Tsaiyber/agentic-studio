"""chat runtime —— 通用对话外壳的**工具层**（runtime/harness 是更高抽象，能力是可插的 /-workflow）。

三层关系（工程规范 §13）：
- **runtime**：会话 + 工作区 VFS + skill 挂载/拉起 + 能力工具注入。**不绑定任何领域/能力**——
  不挂能力时就是普通对话 agent。会话装配在 `session/build.py::build_chat_session`（分层：
  本文件只产工具；重框架装配归 session/infra 层）。
- **能力（capability）**：一组带前缀的工具（`gw_*`）+ 能力 SKILL.md（policy）。经
  `CAPABILITY_TOOLSETS` 注册，按 `capabilities=[...]` 列表注入会话。
  调用形态：`/<能力> @<plugin> <需求>`（约定写在薄 runtime 系统提示里）。
- **plugin（领域）**：挂在 skills 目录下的 skill-set；能力工具以 plugin 名为参数动态消费
  ——**会话不绑死单 plugin**，挂进 /skills 即可被拉起。

意图理解（自然语言→scope）发生在对话层、按 plugin SKILL.md 的维度说明做；
能力层只接 scope dict（grounded_brief.validate_scope 校验）。
"""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from langchain_core.tools import tool

from agentic_studio import prompts
from agentic_studio.core.unit import (
    ExecutionMode,
    ResourceNeed,
    UnitKind,
    UnitManifest,
    UnitRegistry,
)
from agentic_studio.infra.blocks import (
    NUMBER_CHECK,
    RECURSIVE_FANOUT,
    RESEARCH_LOOP,
    WRITING_MICROLOOP,
    register_building_blocks,
)
from agentic_studio.infra.llm import get_chat_model
from agentic_studio.workflows import grounded_brief as gb

# ───────────────────────── runtime 级工具（skill 挂载/拉起）─────────────────────────


def make_runtime_tools(
    skills_root: str,
    active_capabilities: set[str] | None = None,
    *,
    session_skills: str | None = None,
) -> list:
    """list_skills / launch_skill：人把 skill 放进 skills 目录 = 挂载；agent 按需拉起。

    **两个来源**：内置 `skills_root`（只读；能力 `kind: capability` 仅本会话已挂载时才可见/可拉起，
    **挂载=可见 决策 5**，否则"广告但没装备"）+ 会话技能目录 `session_skills`（`workspace/skills`：
    agent 运行期**自造/加载**的 skill —— 始终可见、可拉起，同名覆盖内置。这是自扩展 harness 的读侧。
    """
    root = Path(skills_root)
    sess = Path(session_skills) if session_skills else None
    active = active_capabilities or set()

    def _meta(f: Path) -> tuple[str, str]:
        desc = kind = ""
        for ln in f.read_text(encoding="utf-8").splitlines():
            if ln.startswith("description:"):
                desc = ln.split(":", 1)[1].strip()
            elif ln.startswith("kind:"):
                kind = ln.split(":", 1)[1].strip()
        return desc, kind

    def _gated(name: str, kind: str) -> bool:
        """该内置 skill 是否因"未挂载的能力"而应隐藏（会话 skill 不 gate）。"""
        return kind == "capability" and name not in active

    def _dirs():
        """(skill_dir, is_session) 迭代：会话技能优先、按 name 去重。"""
        seen: set[str] = set()
        bases = ([(sess, True)] if sess else []) + [(root, False)]
        for base, is_sess in bases:
            if not base.is_dir():
                continue
            for d in sorted(base.iterdir()):
                if d.name in seen or not (d / "SKILL.md").is_file():
                    continue
                seen.add(d.name)
                yield d, is_sess

    @tool
    def list_skills() -> str:
        """列出本会话可拉起的 skill（内置已挂载能力/plugin + 会话自造 skill；名称+简介）。"""
        rows = []
        for d, is_sess in _dirs():
            desc, kind = _meta(d / "SKILL.md")
            if not is_sess and _gated(d.name, kind):
                continue  # 内置未挂载能力不广告（决策 5）；会话 skill 始终可见
            rows.append(f"- {d.name}（{'会话' if is_sess else (kind or 'skill')}）：{desc}")
        return "已挂载 skill：\n" + "\n".join(rows)

    @tool
    def launch_skill(name: str) -> str:
        """拉起（加载）一个 skill：返回其 SKILL.md 全文作为后续操作的指引。"""
        for d, is_sess in _dirs():
            if d.name != name:
                continue
            f = d / "SKILL.md"
            _desc, kind = _meta(f)
            if not is_sess and _gated(name, kind):
                avail = "、".join(sorted(active)) or "（无）"
                return (f"能力「{name}」未在本会话挂载（其工具未注入，拉起也调不到）。"
                        f"本会话已挂载能力：{avail}。")
            return f"已拉起 skill「{name}」，按以下指引执行：\n\n{f.read_text(encoding='utf-8')}"
        return f"无此 skill：{name}。可先调 list_skills 查看可用 skill。"

    return [list_skills, launch_skill]


# ───────────────────────── grounded-writing 能力工具集 ─────────────────────────


def make_grounded_write_tools(
    skills_root: str,
    workspace: str,
    model_spec: str,
    closers: list[Callable[[], None]],
    *,
    full_body: bool = True,
    registry: UnitRegistry | None = None,
) -> list:
    """gw_* 工具：以 plugin 名为参数（会话不绑死单 plugin）。

    - plugin 元数据（yaml）与数据源（ProviderSet）**分开懒加载**：查 schema/列 plugin
      不要求 DSN 可连；首次取数才建连接，并把 close 登记进会话 closers。
    - 幂等以 brief_state.json 为准（plugin + 归一化 scope 相等 → 返回既有稿件，跨进程有效）。
    - generate/revise 经同一把 workspace 锁串行化（防同轮并发工具调用交错写产物）。
    - full_body=False（统一 workspace 外壳）：generate 返回摘要 + "先 read_file 再汇报"指引，
      不整篇回灌上下文；True（裸外壳，无文件工具）：返回全文（唯一 grounding 通道）。

    building-block 原语（写作微环/number_check/研究子环等）**从注册表解析**注入 run_brief，
    而非骨架内写死 import（组合点显式；见 docs/refactor-capability-decomposition.md）。
    """
    from agentic_studio.infra.blocks import default_blocks, resolve_blocks

    blocks = resolve_blocks(registry) if registry is not None else default_blocks()
    root = Path(skills_root)
    meta_cache: dict[str, dict] = {}
    pset_cache: dict[str, Any] = {}
    _verifier: list[Any] = []
    wlock = threading.Lock()

    def _verifier_get() -> Any:
        if not _verifier:
            from agentic_studio.infra.research.verify import Verifier

            _verifier.append(Verifier(model_spec))
        return _verifier[0]

    def _meta(name: str) -> dict:
        """plugin 元数据（纯 yaml，不碰数据源）。"""
        if name in meta_cache:
            return meta_cache[name]
        d = root / name
        if not (d / "outline.yaml").is_file():
            avail = [p.parent.name for p in root.glob("*/outline.yaml")]
            raise ValueError(
                f"无此领域 plugin：{name}。可用：{', '.join(avail) or '（无）'}（gw_plugins 可查）"
            )
        meta_cache[name] = {"dir": str(d), "plugin": gb.load_plugin(d)}
        return meta_cache[name]

    def _pset(name: str) -> Any:
        """plugin 数据源（按需建连接、缓存、登记会话级关闭）。"""
        if name not in pset_cache:
            ps = gb.build_provider_set(_meta(name)["dir"])
            closers.append(ps.close)
            pset_cache[name] = ps
        return pset_cache[name]

    def _scope_dict(scope: Any) -> dict:
        if scope is None:
            return {}
        if isinstance(scope, str):
            scope = json.loads(scope or "{}")
        if not isinstance(scope, dict):
            raise ValueError("scope 须为 JSON 对象（dict）")
        return scope

    def _read_state() -> dict | None:
        f = Path(workspace) / gb.STATE_FILE
        if not f.is_file():
            return None
        try:
            return json.loads(f.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return None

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
        p = _meta(plugin)["plugin"]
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
        return _pset(plugin).availability()

    @tool
    def gw_generate(plugin: str, scope: dict | None = None) -> str:
        """按 scope 生成全篇（grounded-write）。scope 是 JSON 对象，键见 gw_scope_schema。
        产物落工作区：/manuscript.md、/evidence/、/judgment_queue.md。"""
        with wlock:
            try:
                info = _meta(plugin)
                pset = _pset(plugin)
                norm = gb.validate_scope(info["plugin"], _scope_dict(scope), pset.validators)
            except ValueError as e:
                return f"无法生成：{e}"
            # 幂等：以落盘状态为准（同 plugin + 同归一化 scope → 不重跑，跨进程有效）
            state = _read_state()
            same = (
                state is not None
                and state.get("plugin_dir") == str(Path(info["dir"]).resolve())
                and state.get("scope") == gb.scope_jsonable(norm)
                and (Path(workspace) / "manuscript.md").is_file()
            )
            if same:
                return _generate_reply(
                    "该 scope 的简报**已生成过**（不重复生成）。", None, full_body, workspace
                )
            overwrite = ""
            if state is not None:
                overwrite = f"（注意：已覆盖此前简报，原范围：{state.get('label', '?')}）\n"
            try:
                res = gb.run_brief(
                    info["dir"], model_spec, workspace,
                    scope=norm, provider_set=pset, verifier=_verifier_get(), blocks=blocks,
                )
            except ValueError as e:
                return f"无法生成：{e}"
            gaps = "；".join(res["gaps"]) if res["gaps"] else "无"
            skipped = "、".join(res["skipped"]) if res["skipped"] else "无"
            errors = ("；**生成失败节：" + "、".join(res["errors"]) + "（可 gw_revise 单节重试）**"
                      if res["errors"] else "")
            head = (
                f"{overwrite}已生成。范围：{res['scope']}；{res['sections']} 节"
                f"（跳过：{skipped}{errors}），证据 {res['evidence']} 条，"
                f"判断队列 {res['judgment_items']} 项；数据缺口：{gaps}"
            )
            return _generate_reply(head, res["manuscript_path"], full_body, workspace)

    @tool
    def gw_revise(plugin: str, section_id: str, instruction: str) -> str:
        """单节修订：按指令重取证据并重写该节（如"3.1 突出建设占用对比"），整篇自动重装配；
        该节旧判断项自动失效（superseded）。不要为局部改动重跑 gw_generate。"""
        with wlock:
            try:
                info = _meta(plugin)
                res = gb.revise_section(
                    info["dir"], workspace, section_id, instruction, model_spec,
                    provider_set=_pset(plugin), verifier=_verifier_get(), blocks=blocks,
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


def _generate_reply(head: str, manuscript_path: str | None, full_body: bool, workspace: str) -> str:
    """generate 的回包：裸外壳回全文（唯一 grounding 通道）；VFS 外壳回摘要+读稿指引。"""
    mp = Path(manuscript_path) if manuscript_path else Path(workspace) / "manuscript.md"
    if full_body:
        body = mp.read_text(encoding="utf-8")
        return (
            f"{head}\n正文已写入工作区 /manuscript.md。\n\n"
            "【以下是简报正文。向用户汇报时只能引用此正文中的内容与数字，"
            "严禁改写、四舍五入或编造任何数字；如需概述也必须忠于下文】\n"
            f"{body}"
        )
    return (
        f"{head}\n正文已写入工作区 /manuscript.md。\n"
        "**汇报前必须先用 read_file 读 /manuscript.md（或相关节），只引用读到的内容与数字；"
        "严禁凭记忆概述、改写或四舍五入。**"
    )


# ───────────────────────── metric-query 能力工具集（正常对话查库真值）─────────────────────────


def make_metric_query_tools(
    skills_root: str,
    workspace: str,
    model_spec: str,
    closers: list[Callable[[], None]],
    *,
    full_body: bool = True,
) -> list:
    """db_* 工具：正常对话里**像简报一样**从指标库取真值。

    复用 plugin datasource.yaml 声明的同一条安全取数路径（MetricStore：只读 +
    指标/地区白名单 + 参数化，agent 不写 SQL、不见 DSN）——所以对话里查到的值与简报
    证据**逐字一致**。以 plugin 名为参数（会话不绑死单 plugin）；provider 懒建、登记会话级关闭。
    """
    root = Path(skills_root)
    pset_cache: dict[str, Any] = {}

    def _store(plugin: str) -> Any:
        if plugin not in pset_cache:
            d = root / plugin
            if not (d / "datasource.yaml").is_file():
                avail = [p.parent.name for p in root.glob("*/datasource.yaml")]
                raise ValueError(
                    f"领域 plugin「{plugin}」无数据源声明。可查库的 plugin："
                    f"{', '.join(avail) or '（无）'}"
                )
            ps = gb.build_provider_set(str(d))
            closers.append(ps.close)
            pset_cache[plugin] = ps
        sp = pset_cache[plugin].providers.get("series")
        store = getattr(sp, "store", None)
        if store is None:
            raise ValueError(f"plugin「{plugin}」的数据源不支持指标查询")
        return store

    def _years(years: str) -> tuple[int, int] | None:
        nums = re.findall(r"\d{4}", years or "")
        if len(nums) >= 2:
            return (int(nums[0]), int(nums[1]))
        if len(nums) == 1:
            return (int(nums[0]), int(nums[0]))
        return None

    @tool
    def db_indicators(plugin: str) -> str:
        """列出该领域指标库里**可查询的全部指标**（code — 名称（单位）[原始/派生]）。
        想查某个具体数值前，先用它确认指标 code（如 SLOPE_0_2_AREA）。"""
        try:
            store = _store(plugin)
        except (ValueError, RuntimeError) as e:
            return f"无法查询：{e}"
        kind_zh = {"raw": "原始", "derived": "派生"}
        rows = [
            f"- {c} — {n}（{u}）[{kind_zh.get(k, k)}]"
            for c, (n, u, k) in sorted(store.indicators().items())
        ]
        return f"plugin「{plugin}」可查指标（{len(rows)} 个）：\n" + "\n".join(rows)

    @tool
    def db_series(plugin: str, code: str, region: str = "", years: str = "") -> str:
        """查某指标在某地区的**历年真值**（直接来自数据库；含确定性派生量：累计变化/变化率/年均）。
        region 缺省=该领域默认地区；years 形如 "2020-2023" 限定区间。
        这是"数据库里这个值是多少"的权威答案——请逐字引用、严禁改写或四舍五入。"""
        try:
            store = _store(plugin)
            e = store.as_evidence(code, region or None, years=_years(years))
        except (ValueError, RuntimeError) as exc:
            return f"无法查询：{exc}"
        if e is None:
            return f"指标 {code} 在{region or '默认地区'}无数据（该年份/地区未覆盖）。"
        return e["text"]

    @tool
    def db_compare(plugin: str, code: str, year: int, parent: str = "") -> str:
        """某指标**某年**在 parent（缺省=默认地区）下各子地区的值（降序）——分区对比。"""
        try:
            store = _store(plugin)
            e = store.region_evidence(code, int(year), parent=parent or None)
        except (ValueError, RuntimeError) as exc:
            return f"无法查询：{exc}"
        if e is None:
            return f"{year}年{parent or '默认地区'}下无 {code} 的分区数据。"
        return e["text"]

    @tool
    def db_coverage(plugin: str) -> str:
        """查该领域指标库**实际覆盖**的地区层级与年份（诚实判断"有没有这个粒度/年份"）。"""
        try:
            store = _store(plugin)
        except (ValueError, RuntimeError) as e:
            return f"无法查询：{e}"
        return store.availability_text()

    return [db_indicators, db_series, db_compare, db_coverage]


# ───────────────────────── 统一功能注册表（harness.md §7）─────────────────────────


def make_geoio_tools(skills_root, workspace, model_spec, closers, *, full_body=True, mounts=None):  # noqa: ANN001
    """geoio capability 工厂：读 shapefile 的工具（pyogrio + shapely）。需 geo extra。

    `mounts`（VFS 前缀→宿主路径）由 build_capability_tools 注入，供工具解析 /loaded/… 到磁盘。
    """
    from agentic_studio.infra.geo import make_geo_tools

    return make_geo_tools(mounts or {}, workspace)


def make_plot_tools(  # noqa: ANN001
    skills_root, workspace, model_spec, closers, *, full_body=True, mounts=None
):
    """plotting capability：对话内画图。两条路：
    - render_chart(code)：**首选**。写一小段 plotly 代码（图赋给 fig），工具执行后把 figure
      存成 figures/*.plotly.json → 对话内联渲染、可导 PNG。figure 由执行产出，LLM 只写代码
      → 快、确定、可复现（同 grounded-write 确定性渲染思路；脚本留痕在 _scripts/）。
    - plot(figure)：需要自定义 Plotly 规格（3D、特殊 layout）时才用；LLM 要吐整张图规格，
      数据多时慢，慎用。
    """
    import os
    import subprocess
    from pathlib import Path

    from langchain_core.tools import tool

    ws = Path(workspace)
    venv = ws / ".venv"
    pybin = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")

    def _ensure_plotly() -> str | None:
        if not pybin.exists():
            ws.mkdir(parents=True, exist_ok=True)
            rv = subprocess.run(
                ["uv", "venv", str(venv)], capture_output=True, text=True, timeout=180)
            if rv.returncode != 0:
                return f"[建会话 .venv 失败] {(rv.stderr or rv.stdout or '')[-800:]}"
        _imp = [str(pybin), "-c", "import plotly"]
        if subprocess.run(_imp, capture_output=True).returncode != 0:
            ri = subprocess.run(
                ["uv", "pip", "install", "--python", str(pybin), "plotly"],
                capture_output=True, text=True, timeout=600)
            if ri.returncode != 0:
                return f"[装 plotly 失败] {(ri.stderr or ri.stdout or '')[-800:]}"
        return None

    @tool
    def render_chart(code: str, title: str = "") -> str:
        """画交互式图（首选，比 plot 快）：写一段 plotly 代码、**把图赋给变量 `fig`**，
        本工具执行代码后把 figure 存成 figures/*.plotly.json，对话内联渲染、可缩放/悬停/导 PNG。
        用 plotly.graph_objects 或 plotly.express；真值内联（来自工具/已读文件，勿编造）；
        中文标签照写，**不要 fig.show()**。例：
          import plotly.graph_objects as go
          fig = go.Figure(go.Bar(x=["库区","下游"], y=[89,399]))
        失败按报错改代码重试。图在对话内自动显示；要写进 .md 报告就用
        ![标题](figures/chart-N.plotly.json) 引用返回的路径，勿自造 .png 名。"""
        err = _ensure_plotly()
        if err:
            return err
        fdir = ws / "figures"
        fdir.mkdir(parents=True, exist_ok=True)
        n = len(list(fdir.glob("*.plotly.json"))) + 1
        rel = f"figures/chart-{n}.plotly.json"
        sdir = ws / "_scripts"
        sdir.mkdir(parents=True, exist_ok=True)
        spath = sdir / f"_chart_{n}.py"
        resolved = code  # VFS 挂载前缀 → 真实主机路径（子进程不在 VFS 里）
        for pfx, host in (mounts or {}).items():
            resolved = resolved.replace(pfx, str(host).replace("\\", "/"))
        wrapper = (
            resolved
            + "\n\nif 'fig' not in dir():\n"
            + "    raise SystemExit('代码里没有把图赋值给变量 fig')\n"
            + f"open(r'''{ws / rel}''', 'w', encoding='utf-8').write(fig.to_json())\n"
        )
        spath.write_text(wrapper, encoding="utf-8")
        try:
            r = subprocess.run(
                [str(pybin), str(spath)], cwd=str(ws),
                capture_output=True, text=True, timeout=180)
        except subprocess.TimeoutExpired:
            return f"[超时 >180s] {rel}（脚本已落盘可改后重跑）"
        if r.returncode != 0:
            return f"[✗ 画图失败] {rel}\n--- stderr ---\n{(r.stderr or '')[-2000:]}"
        return (f"[✓ 已画图] {rel}（对话内已内联渲染、可导 PNG）。"
                f"写进 .md 报告用 ![标题]({rel}) 引用此路径，勿自造 .png 名。")

    @tool
    def plot(figure: dict) -> str:
        """画自定义 Plotly 图（需 3D/特殊 layout 时用；常规对比/趋势优先 render_chart，更快）。
        figure = Plotly 图规格 dict。2D：type 取 bar/scatter/line/pie（带 x/y）；
        3D：type 取 scatter3d/mesh3d/surface（带 x/y/z，layout.scene 配坐标轴标题）。
        例：plot({"data":[{"type":"bar","x":["A","B"],"y":[3,5]}]})。
        必须真的调用本工具图才会出现；不要只在文字里说"上图/下图"。"""
        n = len(figure.get("data", [])) if isinstance(figure, dict) else 0
        return f"已在对话中绘制（{n} 条数据系列）。"

    return [render_chart, plot]


def make_python_tools(  # noqa: ANN001
    skills_root, workspace, model_spec, closers, *, full_body=True, mounts=None
):
    """python-exec capability：在会话工作区生成并运行 Python 脚本（#4）。

    会话私有 `.venv`（`uv venv` 懒建一次）；脚本落 `_scripts/` 持久化（成为工作区产物）；
    可经 uv 装依赖；子进程运行、带超时、回传 stdout/stderr。需 `uv` 在 PATH。
    **路径**：脚本在真实文件系统跑，VFS 挂载前缀（如 `/loaded/…`）自动改写成真实主机路径，
    故脚本可直接用对话里看到的 `/loaded/…` 读挂载数据（须该资源在本会话已挂载）。
    """
    import os
    import subprocess
    from pathlib import Path

    from langchain_core.tools import tool

    ws = Path(workspace)
    venv = ws / ".venv"
    pybin = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")

    def _ensure_venv() -> str | None:
        if pybin.exists():
            return None
        ws.mkdir(parents=True, exist_ok=True)
        r = subprocess.run(["uv", "venv", str(venv)], capture_output=True, text=True, timeout=180)
        return None if r.returncode == 0 else (r.stderr or r.stdout or "")[-800:]

    @tool
    def run_python(code: str, deps: list[str] | None = None, name: str = "") -> str:
        """在会话私有 .venv 里生成并运行一段 Python 脚本，返回运行输出。

        code = 脚本源码；deps = 需要的 pip 包（如 ["pandas","numpy"]，首次装进会话 .venv）；
        name = 脚本文件名（可选，默认自增）。脚本持久化到工作区 `_scripts/` 下、可复跑。
        适合：数据处理/计算/转换/出文件等确定性活（数字由脚本算，不靠你口算）。
        """
        err = _ensure_venv()
        if err:
            return f"[建会话 .venv 失败] {err}"
        sdir = ws / "_scripts"
        sdir.mkdir(parents=True, exist_ok=True)
        stem = (name or f"script_{len(list(sdir.glob('*.py'))) + 1}").removesuffix(".py")
        spath = sdir / f"{stem}.py"
        resolved = code  # VFS 挂载前缀 → 真实主机路径（子进程不在 VFS 里，须改写）
        for pfx, host in (mounts or {}).items():
            resolved = resolved.replace(pfx, str(host).replace("\\", "/"))
        spath.write_text(resolved, encoding="utf-8")
        if deps:
            ri = subprocess.run(
                ["uv", "pip", "install", "--python", str(pybin), *deps],
                capture_output=True, text=True, timeout=600,
            )
            if ri.returncode != 0:
                return f"[装依赖失败] {(ri.stderr or ri.stdout or '')[-800:]}"
        try:
            r = subprocess.run(
                [str(pybin), str(spath)], cwd=str(ws),
                capture_output=True, text=True, timeout=180,
            )
        except subprocess.TimeoutExpired:
            return f"[超时 >180s] 脚本 _scripts/{stem}.py 运行超时（已落盘可改后重跑）"
        out = (r.stdout or "")[-4000:]
        e = (r.stderr or "")[-2000:]
        tag = "✓ 成功" if r.returncode == 0 else f"✗ 退出码 {r.returncode}"
        body = f"[{tag}] _scripts/{stem}.py\n--- stdout ---\n{out or '(空)'}"
        return body + (f"\n--- stderr ---\n{e}" if e else "")

    return [run_python]


def make_memory_tools(  # noqa: ANN001
    skills_root, workspace, model_spec, closers, *, full_body=True, mounts=None
):
    """memory capability：**持久工作记忆**（harness runtime 前沿；roadmap F2）。

    把 `infra/memory.py::Memory` 接成 agent 可见工具——agent 主动记事/回取，落
    `workspace/memory/<key>.md`，**跨回合与续跑仍在**（同 workspace + SqliteSaver 线程续跑）。
    长程任务连贯性靠此：把用户偏好/任务约束/已确认结论/下次接着做的事写下来，不塞进对话上下文。
    """
    from agentic_studio.infra.memory import Memory

    mem = Memory(workspace)

    @tool
    def remember(key: str, text: str) -> str:
        """记一条持久记忆。key=短标识（如 'user_prefs'/'open_q'），text=内容；同 key 覆盖。
        用于：用户偏好、任务约束、已确认结论、下次接着做的事。**长任务开工前先 list_memory。**"""
        mem.note(key, text)
        return f"已记住「{key}」（{len(text)} 字）。"

    @tool
    def recall(key: str) -> str:
        """按 key 读回一条记忆；没有则提示。不确定有哪些时先 list_memory。"""
        v = mem.read(key)
        return v if v is not None else f"无「{key}」这条记忆（用 list_memory 看已有的）。"

    @tool
    def list_memory() -> str:
        """列出已存记忆的 key（开工/续跑时先看有没有相关上下文）。"""
        keys = mem.notes()
        return "已存记忆：" + ("、".join(keys) if keys else "（空）")

    @tool
    def search_memory(query: str) -> str:
        """**长期召回**：按内容检索已存记忆（不确定 key 时用它按主题找回）。返回命中 key + 片段。"""
        hits = mem.search(query)
        if not hits:
            return f"没有与「{query}」相关的记忆。"
        return "相关记忆：\n" + "\n".join(f"- {key}：{snip}" for key, snip in hits)

    return [remember, recall, list_memory, search_memory]


def make_skills_tools(  # noqa: ANN001
    skills_root, workspace, model_spec, closers, *, full_body=True, mounts=None
):
    """skills capability：**自扩展 harness**（前沿）——agent 运行期自造/加载/卸载 skill。

    skill = 一份 SKILL.md（渐进式披露的**政策/操作规程**，编排现有工具；不是新增工具，与
    Anthropic Agent Skills 同模型）。落 `workspace/skills/<slug>/`，随即被 list_skills/launch_skill
    发现拉起——**无需重建引擎**（skill 是按需读取的文件）。写入受 ApprovalGate 可闸、限本会话工作区。
    """
    import shutil

    sdir = Path(workspace) / "skills"
    builtin = Path(skills_root)

    def _slug(name: str) -> str:
        return re.sub(r"[^0-9A-Za-z_一-鿿-]+", "-", name or "").strip("-") or "skill"

    @tool
    def create_skill(name: str, description: str, instructions: str) -> str:
        """自造一个 skill（把一套操作规程/工作流沉淀成可复用政策，编排现有工具）：写 SKILL.md 到
        会话技能库，随即可 list_skills 看到、launch_skill 拉起。name 唯一；禁与内置重名。"""
        slug = _slug(name)
        if (builtin / slug).is_dir():
            return f"「{slug}」与内置 skill 重名，换个名字（禁覆盖内置）。"
        d = sdir / slug
        d.mkdir(parents=True, exist_ok=True)
        (d / "SKILL.md").write_text(
            f"---\nname: {slug}\ndescription: {description}\nkind: skill\n---\n\n{instructions}\n",
            encoding="utf-8",
        )
        return f"已创建会话 skill「{slug}」（list_skills 可见、launch_skill 可拉起）。"

    @tool
    def load_skill(source: str, name: str = "") -> str:
        """从本地文件夹加载一个现成 skill（须含 SKILL.md）到会话技能库。source=文件夹路径。"""
        src = Path(source).expanduser()
        if not (src / "SKILL.md").is_file():
            return f"{source} 下没有 SKILL.md，不是有效 skill 目录。"
        slug = _slug(name or src.name)
        if (builtin / slug).is_dir():
            return f"「{slug}」与内置 skill 重名，用 name= 换个名。"
        shutil.copytree(src, sdir / slug, dirs_exist_ok=True)
        return f"已加载 skill「{slug}」到会话技能库。"

    @tool
    def unload_skill(name: str) -> str:
        """卸载（删除）一个**会话** skill；内置 skill 不可删。"""
        slug = _slug(name)
        d = sdir / slug
        if not d.is_dir():
            return f"会话技能库里没有「{slug}」（内置 skill 不可卸载）。"
        shutil.rmtree(d, ignore_errors=True)
        return f"已卸载会话 skill「{slug}」。"

    return [create_skill, load_skill, unload_skill]


def make_compaction_tools(  # noqa: ANN001
    skills_root, workspace, model_spec, closers, *, full_body=True, mounts=None
):
    """compaction capability：上下文管理/压缩的 **workspace-as-state 形态**（前沿）。

    与 deepagents 默认摘要器（in-context 压历史）+ ToolResultOffload（单条结果卸载）成体系：
    `compact` 把进展压成**结构化、可续跑的检查点**落 `workspace/progress.md`——上下文被摘要/精简、
    甚至换会话续跑后，agent 仍能 read_file `/progress.md` 找回主线。确定性、provider 无关。
    """
    prog = Path(workspace) / "progress.md"

    @tool
    def compact(done: str, key_facts: str = "", open_items: str = "", next_step: str = "") -> str:
        """把当前进展压成结构化检查点写入 /progress.md（长任务里周期性调用；同调覆盖）。
        done=已完成、key_facts=关键事实/数字、open_items=未决项、next_step=下一步。
        上下文被压缩/换会话后 read_file /progress.md 即可找回主线——不必把全过程留在对话里。"""
        parts = ["# 进展检查点\n", f"## 已完成\n{done.strip() or '（无）'}\n"]
        for title, val in (("关键事实", key_facts), ("未决", open_items), ("下一步", next_step)):
            if val.strip():
                parts.append(f"## {title}\n{val.strip()}\n")
        body = "\n".join(parts)
        prog.parent.mkdir(parents=True, exist_ok=True)
        prog.write_text(body, encoding="utf-8")
        return (f"已压缩进展到 /progress.md（{len(body)} 字）。"
                "上下文被摘要/精简后 read_file /progress.md 可找回主线。")

    @tool
    def read_progress() -> str:
        """读回进展检查点（/progress.md）；续跑/长任务开工时先看它。"""
        if prog.is_file():
            return prog.read_text(encoding="utf-8")
        return "尚无进展检查点（compact 后生成）。"

    return [compact, read_progress]


def make_compute_tools(  # noqa: ANN001
    skills_root, workspace, model_spec, closers, *, full_body=True, mounts=None
):
    """compute capability：**受控计算沙箱**（数据计算骨架 B1；权限围栏第3道）。见 infra/compute.py。

    区别于 python-exec：沙箱 env 已擦净——计算代码**读不到 DSN/密钥、不能凭凭据外传**；只读
    compute/inputs、只写 compute/outputs，产溯源清单 compute/manifest.json（计算 grounding）。
    """
    from agentic_studio.infra.compute import ComputeSandbox

    sb = ComputeSandbox(workspace)

    @tool
    def run_compute(code: str) -> str:
        """在**受控计算沙箱**里跑纯计算代码（cwd=compute/；读 inputs/、写 outputs/，相对路径）。
        沙箱 env 已擦净——读不到任何 DSN/密钥、不能凭凭据外传（区别于 run_python）。产溯源清单
        compute/manifest.json（输入/代码/结果 sha256）。用于把已组织好的数据做确定性计算（库容/统计/
        转换）——数字由代码算、不靠口算。先把输入 write_file 到 compute/inputs/，再在代码里读它。"""
        r = sb.run(code)
        tag = "✓" if r["ok"] else "✗"
        body = f"[{tag} 受控计算]\n--- stdout ---\n{r['stdout'] or '(空)'}"
        if not r["ok"]:
            body += f"\n--- stderr ---\n{r['stderr']}"
        return body + "\n结果在 compute/outputs/，溯源在 compute/manifest.json（read_file 可查）。"

    return [run_compute]


def make_data_compute_tools(  # noqa: ANN001
    skills_root, workspace, model_spec, closers, *, full_body=True, mounts=None
):
    """data-compute **workflow driver**：agent 用工具编排复杂计算（骨架 B1 的 agent 面）。

    三档同一套语义（不变量 9：只暴露能力级动作，不暴露"跑第 3 步"这类实现微步）：
    - **简单**：`run_compute`（compute capability，同步秒级）——不在这里，另挂。
    - **中等**：`dc_submit` 起一个长作业，立刻返回 job_id；`dc_status` / `dc_result` / `dc_cancel`。
    - **复杂**：`dc_submit_graph` 提交声明式计算图（多分支/循环/检查点），`dc_graph_status` 推进。

    异步是关键：长计算不阻塞 agent 主循环，agent 提交后可以先干别的、**跨回合**回来查
    （工作区即状态）。图的推进是 poll 驱动的，故引擎重启后下一次查询自然从检查点接上。
    """
    from agentic_studio.core.compute_plan import ComputePlan
    from agentic_studio.infra.compute_graph import ComputeGraph
    from agentic_studio.infra.compute_jobs import ComputeJobRunner

    jobs = ComputeJobRunner(workspace)
    graphs = ComputeGraph(workspace)

    def _fmt(st: dict) -> str:
        parts = [f"[{st['state']}] {st.get('job_id') or st.get('graph_id')}"]
        if st.get("progress"):
            parts.append(f"进度 {st['progress']}")
        if st.get("running"):
            parts.append(f"在跑: {', '.join(st['running'])}")
        if st.get("outputs"):
            parts.append(f"产物: {', '.join(st['outputs'])}")
        if st.get("error"):
            parts.append(f"错误: {st['error']}")
        return " · ".join(parts)

    @tool
    def dc_submit(code: str, timeout: float | None = None, name: str = "") -> str:
        """提交一个**长时计算作业**（异步，立刻返回 job_id，不阻塞对话）。

        代码在受控沙箱里跑：cwd 是作业目录，读 `inputs/`、写 `outputs/`（相对路径）；env 已擦净，
        读不到任何 DSN/密钥。适合跑几分钟到几十分钟的处理。提交后用 dc_status 查、dc_result 取。
        超时（秒）由沙箱自己执行，不依赖你来轮询。"""
        jid = jobs.submit(code, timeout=timeout, name=name)
        return f"已提交作业 {jid}（异步在跑）。用 dc_status('{jid}') 查进度。"

    @tool
    def dc_status(job_id: str) -> str:
        """查一个计算作业的状态。

        running / succeeded / failed / timeout / cancelled / interrupted。"""
        return _fmt(jobs.status(job_id))

    @tool
    def dc_result(job_id: str) -> str:
        """取一个已完成作业的结果：产物清单、stdout 尾、溯源清单路径（manifest.json）。"""
        r = jobs.result(job_id)
        if r["state"] not in ("succeeded", "failed", "timeout", "cancelled", "interrupted"):
            return _fmt(r) + "（尚未结束）"
        body = _fmt(r)
        if r.get("stdout"):
            body += f"\n--- stdout ---\n{r['stdout'][-2000:]}"
        if r.get("stderr") and r["state"] != "succeeded":
            body += f"\n--- stderr ---\n{r['stderr'][-1000:]}"
        return body + f"\n产物在 {r.get('outputs_dir')}，溯源在 {r.get('manifest_path')}"

    @tool
    def dc_cancel(job_id: str) -> str:
        """取消一个还在跑的计算作业（区别于停止本回合）。"""
        return _fmt(jobs.cancel(job_id))

    @tool
    def dc_jobs() -> str:
        """列出本会话所有计算作业及其状态（最近的在前）。"""
        rows = jobs.list()
        if not rows:
            return "（还没有计算作业）"
        return "\n".join(f"- {r['job_id']} [{r['state']}] {r.get('name', '')}" for r in rows)

    @tool
    def dc_submit_graph(plan_json: str) -> str:
        """提交一张**计算图**（复杂计算：多分支 / 循环 / 检查点），异步执行，立刻返回 graph_id。

        plan_json 形如：
        {"name":"库容", "steps":[
          {"id":"prep","code":"...写 outputs/x.json..."},
          {"id":"solve","needs":["prep"],"code":"...读 inputs/prep/x.json...",
           "repeat":{"until":{"step":"solve","file":"m.json","key":"err","lt":0.01},"max_iters":8}},
          {"id":"report","needs":["solve"],
           "when":{"step":"solve","file":"m.json","key":"ok","equals":true},"code":"..."}]}

        规则：① 上游产物自动投放到下游的 `inputs/<上游id>/`；循环时上一轮产物在 `inputs/_prev/`。
        ② 分支(when)与循环(until)的判据必须是**确定性谓词**——读某步 outputs 里某个 JSON 的字段
        与阈值比较，不能是主观判断（否则不可复现）。③ 每步一个沙箱作业，各有溯源清单。
        ④ 坏图（重复 id / 未知依赖 / 成环）在提交期就被拒。"""
        try:
            plan = ComputePlan.model_validate_json(plan_json)
            gid = graphs.submit(plan)
        except ValueError as e:
            return f"[✗ 计算图被拒] {e}"
        return f"已提交计算图 {gid}。用 dc_graph_status('{gid}') 推进并查看进度。"

    @tool
    def dc_graph_status(graph_id: str) -> str:
        """推进并查看一张计算图（poll 驱动：每次调用把图往前推一格，幂等）。"""
        st = graphs.status(graph_id)
        lines = [_fmt(st)]
        for sid, e in st["steps"].items():
            lines.append(f"  - {sid}: {e.get('state')}"
                         + (f" (iter {e['iter']})" if e.get("iter") else "")
                         + (f" ⚠ {e['error']}" if e.get("error") else ""))
        return "\n".join(lines)

    @tool
    def dc_graph_cancel(graph_id: str) -> str:
        """取消整张计算图（杀掉在跑的步骤，未起的标记取消）。"""
        return _fmt(graphs.cancel(graph_id))

    return [dc_submit, dc_status, dc_result, dc_cancel, dc_jobs,
            dc_submit_graph, dc_graph_status, dc_graph_cancel]


def build_default_unit_registry() -> UnitRegistry:
    """内置功能单位（§7）：capability 带工具工厂；workflow 先 manifest-only（经驱动器调）。

    这是"单一注册表替掉两套"的落点：capability 与 workflow 同表，以 kind 区分。
    """
    reg = UnitRegistry()
    # grounded-writing：**真 workflow**（组合可复用 building-block 原语），带 agent-facing driver
    # 工具集（gw_*）。用户可见名 /grounded-writing 不变；编排从组合的原语解析（组合点显式化，
    # 见 docs/refactor-capability-decomposition.md）。
    reg.register(
        UnitManifest(
            name="grounded-writing", kind=UnitKind.WORKFLOW,
            execution_mode=ExecutionMode.GUARDED,  # 出交付物、带深度（护栏 enforcement 待建，§26）
            description="有据写作：证据驱动+引用+数字护栏+判断队列+诚实缺口（/grounded-writing）",
            composes=[WRITING_MICROLOOP, NUMBER_CHECK, RESEARCH_LOOP, RECURSIVE_FANOUT],
            tools=["gw_plugins", "gw_scope_schema", "gw_availability", "gw_generate",
                   "gw_revise", "gw_judgments", "gw_resolve_judgment"],
        ),
        factory=make_grounded_write_tools, origin="builtin",
    )
    # data-compute：**第二个 workflow 骨架**（platform §1「骨架×领域」的第二个样本）。
    # 与写作骨架并列注册 → 「骨架可复数」从断言变成注册表里的结构事实。
    # grounding 的第二形态：计算 grounding（结果⊆计算⊆输入、可复现），由每步的 manifest 承载；
    # 对照写作骨架的保真 grounding（重读来源核对论断）。architecture 不变量 4。
    reg.register(
        UnitManifest(
            name="data-compute", kind=UnitKind.WORKFLOW,
            execution_mode=ExecutionMode.GUARDED,  # 出交付物、跑代码：禁运行期注入工具 + 禁 exec
            description="数据计算：agent 编排复杂计算——异步长作业 + 多分支/循环/检查点计算图，"
                        "全程受控沙箱（env 擦净）+ 溯源清单（/data-compute）",
            composes=[NUMBER_CHECK],  # 输出数字须对得上计算产物（B2 与写作骨架共用同一原语）
            tools=["dc_submit", "dc_status", "dc_result", "dc_cancel", "dc_jobs",
                   "dc_submit_graph", "dc_graph_status", "dc_graph_cancel"],
        ),
        factory=make_data_compute_tools, origin="builtin",
    )
    # 可复用编排原语（building-block；agent_facing=False；供上面的 workflow 组合，不作 agent tool）
    register_building_blocks(reg)
    reg.register(
        UnitManifest(
            name="metric-query", kind=UnitKind.CAPABILITY,
            execution_mode=ExecutionMode.AUTONOMOUS,  # 纯数据叶子，不产交付物
            description="指标库查询：对话里查某指标某地区某年真值（MetricStore 同源同值）",
            tools=["db_indicators", "db_series", "db_compare", "db_coverage"],
        ),
        factory=make_metric_query_tools, origin="builtin",
    )
    reg.register(
        UnitManifest(
            name="geoio", kind=UnitKind.CAPABILITY,
            execution_mode=ExecutionMode.AUTONOMOUS,  # 纯读取叶子，不产交付物
            description="地理数据 I/O：读 shapefile(.shp) 几何/属性 + 确定性属性统计（pyogrio；需 geo extra）",
            tools=["shapefile_info", "read_shapefile_sample", "shapefile_stats"],
        ),
        factory=make_geoio_tools, origin="builtin",
    )
    reg.register(
        UnitManifest(
            name="plotting", kind=UnitKind.CAPABILITY,
            execution_mode=ExecutionMode.AUTONOMOUS,  # 纯渲染叶子，不产交付物
            description="对话内画图：render_chart(写 plotly 码→执行产 figure，首选)/plot(figure)",
            tools=["render_chart", "plot"],
        ),
        factory=make_plot_tools, origin="builtin",
    )
    reg.register(
        UnitManifest(
            name="python-exec", kind=UnitKind.CAPABILITY,
            execution_mode=ExecutionMode.AUTONOMOUS,  # 工具叶子；审批模式下 ApprovalGate 可闸
            description="Python 脚本：会话私有 .venv(uv) 跑脚本、装依赖、回传输出（#4）",
            tools=["run_python"],
        ),
        factory=make_python_tools, origin="builtin",
    )
    reg.register(
        UnitManifest(
            name="memory", kind=UnitKind.CAPABILITY,
            execution_mode=ExecutionMode.AUTONOMOUS,  # 记事/回取叶子，不产交付物
            description="分层记忆：工作层 remember/recall + 长期召回 search_memory（跨回合持久）",
            tools=["remember", "recall", "list_memory", "search_memory"],
        ),
        factory=make_memory_tools, origin="builtin",
    )
    reg.register(
        UnitManifest(
            name="skills", kind=UnitKind.CAPABILITY,
            execution_mode=ExecutionMode.AUTONOMOUS,  # 写会话工作区；审批模式下 ApprovalGate 可闸
            description="自扩展技能：运行期自造/加载/卸载会话 skill（SKILL.md 政策，编排现有工具）",
            tools=["create_skill", "load_skill", "unload_skill"],
        ),
        factory=make_skills_tools, origin="builtin",
    )
    reg.register(
        UnitManifest(
            name="compaction", kind=UnitKind.CAPABILITY,
            execution_mode=ExecutionMode.AUTONOMOUS,  # 写 /progress.md 检查点，不产交付物
            description="上下文压缩：compact 进展→/progress.md 可续跑检查点 + read_progress 找回",
            tools=["compact", "read_progress"],
        ),
        factory=make_compaction_tools, origin="builtin",
    )
    reg.register(
        UnitManifest(
            name="compute", kind=UnitKind.CAPABILITY,
            execution_mode=ExecutionMode.AUTONOMOUS,  # 受控沙箱；env 擦净，比 python-exec 更严
            description="受控计算沙箱：run_compute 在擦净 env(无DSN/密钥)跑纯计算 + 溯源清单（B1）",
            tools=["run_compute"],
        ),
        factory=make_compute_tools, origin="builtin",
    )
    # grounded-write：向后兼容**别名** workflow（旧名；plugin targets / 轨迹 / 脚本仍引用）→
    # 组合真 workflow grounded-writing（resolve_units 递归到其 driver）。
    reg.register(
        UnitManifest(
            name="grounded-write", kind=UnitKind.WORKFLOW,
            description="有据写作驱动器（grounded-writing 的别名，向后兼容）",
            composes=["grounded-writing"],
        ), origin="builtin",
    )
    reg.register(
        UnitManifest(
            name="deepresearch", kind=UnitKind.WORKFLOW,
            execution_mode=ExecutionMode.AUTONOMOUS,  # deep-research skill 跑默认循环（web 驱动）
            description="深度研究（两阶段、文件化、带引用）",
            tools=["web_search", "web_read"],
        ), origin="builtin",
    )
    return reg


DEFAULT_UNIT_REGISTRY = build_default_unit_registry()

# 兼容视图（派生自单一注册表）：旧引用 CAPABILITY_TOOLSETS 继续可用，但来源已是 UnitRegistry。
# 口径 = 可挂载单位（叶子能力 + workflow driver）；building-block 原语（agent_facing=False）不入表。
CAPABILITY_TOOLSETS: dict[str, Callable[..., list]] = {
    m.name: DEFAULT_UNIT_REGISTRY.get(m.name).factory
    for m in DEFAULT_UNIT_REGISTRY.mountable()
}


def scan_plugins(skills_root: str) -> list[UnitManifest]:
    """扫 skills 目录，把领域 plugin（含 outline.yaml 的 skill-set）登记为 kind=plugin 功能单位。

    领域 plugin 是 grounded-writing 等能力的 **provider**（§11）：提供大纲/数据源/文风知识。
    资源（DB DSN）从 datasource.yaml 的 dsn_env 读出登记进 manifest.resources（懒连，§13）。
    """
    import yaml

    root = Path(skills_root)
    out: list[UnitManifest] = []
    for d in sorted({p.parent for p in root.glob("*/outline.yaml")}):
        desc = ""
        sk = d / "SKILL.md"
        if sk.is_file():
            for ln in sk.read_text(encoding="utf-8").splitlines():
                if ln.startswith("description:"):
                    desc = ln.split(":", 1)[1].strip()
                    break
        resources: list[ResourceNeed] = []
        ds = d / "datasource.yaml"
        if ds.is_file():
            try:
                cfg = yaml.safe_load(ds.read_text(encoding="utf-8")) or {}
                if cfg.get("dsn_env"):
                    resources.append(ResourceNeed(kind="db", ref=str(cfg["dsn_env"])))
            except Exception:  # noqa: BLE001
                pass
        # 扫到的 plugin 均含 outline.yaml（grounded-write 骨架的领域填充）→ 默认 targets；
        # 将来 plugin 可在 outline.yaml 显式声明所适配的 workflow 骨架（roadmap A2/B1）。
        out.append(UnitManifest(
            name=d.name, kind=UnitKind.PLUGIN, description=desc, resources=resources,
            targets=["grounded-write"],
        ))
    return out


def build_unit_registry(skills_root: str | None = None) -> UnitRegistry:
    """统一注册表（§7）= 内置功能 + （可选）扫描到的领域 plugin。三类同表。"""
    reg = build_default_unit_registry()
    if skills_root:
        for m in scan_plugins(skills_root):
            reg.register(m, origin="plugin", override=True)
    return reg


def build_capability_tools(
    skills_root: str,
    workspace: str,
    model_spec: str,
    capabilities: Sequence[str],
    *,
    full_body: bool = True,
    registry: UnitRegistry | None = None,
    mounts: dict[str, str] | None = None,
) -> tuple[list, list[Callable[[], None]]]:
    """runtime 工具 + 按列表注入的能力工具。返回 (tools, closers)——closers **传引用**给会话
    （能力工具运行中途登记新关闭器，如 plugin 首次取数建的连接）。

    挂载集 = capabilities：据此装配工具 **并** 决定 list_skills/launch_skill 可见性（决策 5）。
    `mounts`（VFS 前缀→宿主路径）按需注入给声明了 `mounts` 形参的工厂（如 geoio 解析 /loaded/…）。
    """
    import inspect

    reg = registry or DEFAULT_UNIT_REGISTRY
    closers: list[Callable[[], None]] = []
    cap_tools: list = []
    active: set[str] = set()
    mountable = {m.name for m in reg.mountable()}  # 叶子能力 + workflow driver（gw 等）
    avail = sorted(mountable)
    for cap in capabilities:
        if cap not in mountable:
            raise ValueError(f"不可挂载的能力/工作流：{cap}。可挂载：{', '.join(avail)}")
        factory = reg.get(cap).factory
        params = inspect.signature(factory).parameters
        kw: dict[str, Any] = {"full_body": full_body}
        if mounts is not None and "mounts" in params:
            kw["mounts"] = mounts
        if "registry" in params:  # workflow driver 据此从注册表解析 building-block 原语
            kw["registry"] = reg
        cap_tools += factory(skills_root, workspace, model_spec, closers, **kw)
        active.add(cap)
    # 会话技能目录（workspace/skills）：list_skills/launch_skill 也扫它 → agent 自造/加载的可拉起
    session_skills = str(Path(workspace) / "skills")
    tools = make_runtime_tools(skills_root, active, session_skills=session_skills) + cap_tools
    return tools, closers


# ───────────────────────── 裸 langgraph 外壳（实验/调试用）─────────────────────────


def build_react_agent(
    workspace: str,
    model_spec: str,
    *,
    skills_root: str,
    capabilities: Sequence[str] = ("grounded-writing",),
    checkpointer: Any = None,
) -> Any:
    """裸 langgraph 外壳（无 VFS/文件工具；轻、便宜，验证意图→执行用）。

    无文件工具 ⇒ gw_generate 用 full_body=True（全文回包是它唯一的 grounding 通道）。
    生产会话外壳见 session/build.py::build_chat_session（统一 workspace + 持久线程）。
    """
    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.prebuilt import create_react_agent

    tools, _closers = build_capability_tools(
        skills_root, workspace, model_spec, capabilities, full_body=True
    )
    return create_react_agent(
        get_chat_model(model_spec, temperature=0),
        tools,
        prompt=prompts.load("runtime_sys"),
        checkpointer=checkpointer or MemorySaver(),
    )
