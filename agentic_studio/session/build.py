"""把声明（SessionSpec / TaskSpec）装配成 SessionEngine（架构 §5.1 / platform §10）。

两个入口、一条构造路径：
- `build(SessionSpec)`：声明式、受限会话（闸1 仅注入已解析单位的工具；闸3 allow_exec=False）。
- `build_session(TaskSpec, tools=…)`：原始/内部会话（显式 tools、allow_exec=True），用于 debug
  `chat` 与 deepresearch（skill 驱动）。
二者最终都经 `_construct(...)` 造 DeepAgentsSession（单一构造点）。换裸 LangGraph 只在此换引擎，
业务侧（cli/tools/skills）不动——返回类型是 infra.session.SessionEngine Protocol。

权限四围栏（platform §8.2）的代码落点：闸1 挂载集=`resolve_units`+build（仅注入已解析单位工具）；
闸2 policy=DeepAgentsSession 的 HumanApprovalMiddleware；闸3 sandbox=本文件的 `allow_exec` 开关；
闸4 预算/深度=`infra/swarm/registry` 的 spawn 深度封顶。
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from agentic_studio.core import TaskSpec
from agentic_studio.core.unit import ExecutionMode, SessionSpec, UnitKind, UnitRegistry
from agentic_studio.infra.session import SessionEngine

DEFAULT_MODEL = "deepseek:deepseek-v4-flash"

# 执行档严格度（取所挂功能里最严的一档来分派引擎，platform §8/§10）
_STRICTNESS = {ExecutionMode.AUTONOMOUS: 0, ExecutionMode.GUARDED: 1, ExecutionMode.SCRIPTED: 2}


def resolve_units(units: list[str], registry: UnitRegistry) -> tuple[list[str], ExecutionMode]:
    """展开功能单位 → (去重的**可注入**单位名列表, 最严执行档)。

    可注入 = agent-facing 叶子能力 + agent-facing workflow driver（有工厂）。
    - workflow 的 composes 递归并入；building-block 原语（`agent_facing=False`）不注入为 agent
      工具（守不变量 9），仅被 workflow 组合。
    - agent-facing workflow（有 driver 工厂，如 grounded-writing）**注入其自身**（driver 工具集）；
      无工厂的别名/空壳 workflow 只递归 composes。
    - plugin 不经 units 解析（用 @plugin 引用，platform §7）；未知单位 registry.get 抛 KeyError。
    """
    caps: list[str] = []
    seen: set[str] = set()
    mode = ExecutionMode.AUTONOMOUS

    def _add(name: str) -> None:
        nonlocal mode
        entry = registry.get(name)
        m = entry.manifest
        if _STRICTNESS[m.execution_mode] > _STRICTNESS[mode]:
            mode = m.execution_mode
        if m.agent_facing and name not in seen:
            # 叶子能力直接注入；workflow 仅在带 driver 工厂时注入自身（否则只当编排壳递归）
            if m.kind is UnitKind.CAPABILITY or (
                m.kind is UnitKind.WORKFLOW and entry.factory is not None
            ):
                seen.add(name)
                caps.append(name)
        if m.kind is UnitKind.WORKFLOW:
            for c in m.composes:
                _add(c)

    for u in units:
        _add(u)
    return caps, mode


def apply_resource_delta(
    spec: SessionSpec,
    *,
    add_mounts: dict[str, str] | None = None,
    remove_mounts: list[str] | None = None,
    add_db: list[tuple[str, str]] | None = None,
    remove_db: list[str] | None = None,
    corpus_dir: str | None = None,
) -> SessionSpec:
    """热加载/卸载：算出资源变更后的新 SessionSpec（**纯函数**，不动 spec 本体）。

    调用方据此 `build()` 重建引擎——同 session_id/workspace → SqliteSaver 恢复线程态，**对话不断**
    （避开 Mirage live-mount 内部，即 #7 脆弱面）。同前缀/alias：先删后加，add 优先（= 覆盖）。
    `corpus_dir=""` 表示卸载 corpus；`None` 表示不变。
    """
    mounts = dict(spec.mounts)
    for p in remove_mounts or []:
        mounts.pop(p, None)
    mounts.update(add_mounts or {})
    db = list(spec.db_specs)
    if remove_db:
        drop = set(remove_db)
        db = [(a, d) for a, d in db if a not in drop]
    for alias, dsn in add_db or []:
        db = [(a, d) for a, d in db if a != alias] + [(alias, dsn)]  # 同 alias 覆盖
    update: dict[str, Any] = {"mounts": mounts, "db_specs": db}
    if corpus_dir is not None:
        update["corpus_dir"] = corpus_dir or None
    return spec.model_copy(update=update)


def _validate_resources(
    unit_names: list[str], registry: UnitRegistry, db_specs: list[tuple[str, str]]
) -> None:
    """装配期资源校验（F1 / platform §10）：已解析功能声明的资源须可满足，否则在装配期清晰报错
    （而非在工具调用时神秘失败）。覆盖 db（dsn_env 在 env/db_specs）与 corpus（路径须存在）。
    """
    import os
    from pathlib import Path

    aliases = {a for a, _ in db_specs}
    problems: list[str] = []
    for name in unit_names:
        for r in registry.get(name).manifest.resources:
            if r.kind == "db" and not os.environ.get(r.ref) and r.ref not in aliases:
                problems.append(f"功能 '{name}' 需 db 资源 {r.ref}（env 未设、不在 db_specs）")
            elif r.kind == "corpus" and not Path(r.ref).exists():
                problems.append(f"功能 '{name}' 需 corpus 资源 {r.ref}（路径不存在）")
    if problems:
        raise ValueError("资源不可满足（platform §10 装配校验）：\n" + "\n".join(problems))


def _build_scripted(spec: SessionSpec, registry: UnitRegistry) -> SessionEngine:
    """scripted 档装配（C1）：派发到声明 scripted 的 workflow 的引擎工厂（私有子图）。

    平台只做派发与校验；私有子图实现由该 workflow 的 `factory(spec) -> SessionEngine` 提供
    （与 capability 工厂签名不同——capability 产工具，scripted workflow 产引擎）。声明 scripted
    却无 factory → 拒绝（不许"声明强约束却走全自主路径"，platform §8.1）。
    """
    scripted = [
        u for u in spec.units
        if registry.get(u).manifest.execution_mode is ExecutionMode.SCRIPTED
    ]
    if len(scripted) != 1:
        raise ValueError(
            f"scripted 会话须恰有一个顶层 scripted workflow；units={spec.units} 命中 {scripted}"
            "（嵌套 scripted 暂不支持，请直接声明该 workflow）。"
        )
    entry = registry.get(scripted[0])
    if entry.factory is None:
        raise ValueError(
            f"workflow '{scripted[0]}' 声明 scripted 但未提供引擎工厂（私有子图）——"
            "平台拒绝'声明强约束却走全自主路径'的装配（platform §8.1）。"
        )
    from agentic_studio.infra.session_registry import write_session_meta

    write_session_meta(spec.workspace_root, spec.session_id, plugin=",".join(spec.units))
    return entry.factory(spec)


def _budget_from_env() -> tuple[int, float | None]:
    """预算闸（权限围栏 4 的「预算」侧，此前只有 swarm 深度）。

    - `AS_MAX_STEPS`（默认 60）：每回合图步数硬顶，防跑飞的 agent 无限自循环。
      LangGraph 默认 25，对带工具的长任务偏紧，故显式抬到 60 并变成一道可调的闸。
    - `AS_MAX_COST_USD`（未设 = 不限）：会话累计成本上限，超额拒绝开新回合。
    坏值不静默吞：回落到默认，不让一个错拼的 env 悄悄把闸拆了。
    """
    import os

    try:
        steps = int(os.environ.get("AS_MAX_STEPS") or 60)
    except ValueError:
        steps = 60
    raw = os.environ.get("AS_MAX_COST_USD")
    try:
        cost = float(raw) if raw else None
    except ValueError:
        cost = None
    return steps, cost


def _construct(
    *,
    session_id: str,
    workspace_root: str,
    model: str,
    tools: list[Any],
    allow_exec: bool,
    skills_mounts: dict[str, str] | None = None,
    skills: list[str] | None = None,
    system_prompt: str | None = None,
    db_registry: Any = None,
    checkpointer: Any = None,
    closers: Sequence[Callable[[], None]] | None = None,
) -> SessionEngine:
    """单一引擎构造点：所有装配入口经此造 DeepAgentsSession（换引擎只动这里）。

    `allow_exec` 是权限闸3（sandbox）的显式开关：build() 的受限会话传 False；build_session 的
    原始/内部会话传 True。延迟 import 重依赖（deepagents/mirage）。
    """
    from agentic_studio.infra.deepagents_engine import DeepAgentsSession

    max_steps, max_cost_usd = _budget_from_env()
    return DeepAgentsSession(
        session_id=session_id,
        workspace_root=workspace_root,
        model=model,
        tools=tools,
        skills=skills,
        skills_mounts=skills_mounts or None,
        system_prompt=system_prompt,
        checkpointer=checkpointer,
        max_steps=max_steps,
        max_cost_usd=max_cost_usd,
        allow_exec=allow_exec,
        db_registry=db_registry,
        closers=closers,
    )


def build_session(
    task: TaskSpec,
    *,
    model: str = DEFAULT_MODEL,
    skills: list[str] | None = None,
    skills_dir: str | None = None,
    tools: Sequence[Callable | Any] | None = None,
    enable_web: bool = False,
    system_prompt: str | None = None,
    db_specs: list[tuple[str, str]] | None = None,
) -> SessionEngine:
    """根据 TaskSpec 构造一个隔离会话。

    原始/内部装配（显式 tools/skills、**allow_exec=True**、无 sqlite 续跑）：用于 debug `chat`
    与 deepresearch（skill 驱动）。声明式受限会话请用 `build(SessionSpec)`。

    - db_specs=[(alias, dsn), ...]：每个库挂为只读 /db/<alias>。
    - skills_dir：仓库内 skill 源目录，只读挂为 /skills 并加入 create_deep_agent(skills=…)。
    - enable_web：追加 Tavily web 搜索/抓取工具（缺 key 时静默跳过）。
    """
    from agentic_studio.infra.resources import build_db_registry

    skills_sources = list(skills or [])
    skills_mounts: dict[str, str] = {}
    if skills_dir:
        skills_sources.append("/skills")
        skills_mounts["/skills"] = str(skills_dir)

    tool_list: list[Any] = list(tools or [])
    if enable_web:
        from agentic_studio.infra.web import make_web_tools

        tool_list += make_web_tools()

    return _construct(
        session_id=task.task_id,
        workspace_root=task.workspace_path,
        model=model,
        tools=tool_list,
        allow_exec=True,  # 闸3：原始/内部会话放行 exec（非受限写作会话）
        skills=skills_sources or None,
        skills_mounts=skills_mounts,
        system_prompt=system_prompt,
        db_registry=build_db_registry(db_specs or []),
    )


def build(
    spec: SessionSpec,
    *,
    skills_root: str,
    registry: UnitRegistry | None = None,
    extra_tools: Sequence[Any] | None = None,
    system_prompt: str | None = None,
) -> SessionEngine:
    """SessionSpec → SessionEngine：统一的声明式装配主路径（platform §10）。

    - 解析 spec.units（composes 递归）→ capability 工具；按最严执行档分派引擎。
    - 执行档：autonomous / guarded 走 deepagents 默认循环；**scripted 派发到该 workflow 的引擎
      工厂（私有子图，`factory(spec)->SessionEngine`）；声明 scripted 却无 factory → 拒绝**（C1）。
    - 权限围栏（platform §8.2）：闸1 挂载集=仅注入已解析单位的工具，且 **guarded 档额外禁运行期
      注入工具（extra_tools / 裸 spawn）**；闸3 sandbox=allow_exec 默认 deny。
    - 资源校验（F1）：声明的 db 资源须可满足（dsn_env 在 env/db_specs），否则装配期报错。
    - /skills、/corpus 只读挂载；持久线程态 SqliteSaver；closers 传引用（运行中登记的关闭器
      也在 close 时执行）。写 .session.json 记产品语义。
    """
    reg = registry
    if reg is None:
        from agentic_studio.workflows.chat_runtime import DEFAULT_UNIT_REGISTRY

        reg = DEFAULT_UNIT_REGISTRY
    caps, mode = resolve_units(spec.units, reg)
    if mode is ExecutionMode.SCRIPTED:
        return _build_scripted(spec, reg)  # C1：派发到私有子图引擎工厂
    # 闸（platform §8.1）：guarded 禁运行期注入工具（含裸 spawn）——只用声明的能力工具。
    if mode is ExecutionMode.GUARDED and extra_tools:
        raise ValueError(
            "guarded 档禁止运行期注入工具（extra_tools，含裸 spawn）；"
            "只用 manifest 声明的能力工具（platform §8.1）。"
        )
    _validate_resources(caps, reg, spec.db_specs)  # F1：声明资源须可满足，否则装配期报错

    # 解析通过 → 拉起重依赖构造引擎（保持 build.py 的延迟 import 纪律）
    from agentic_studio import prompts
    from agentic_studio.infra.deepagents_engine import make_sqlite_checkpointer
    from agentic_studio.infra.resources import build_db_registry
    from agentic_studio.infra.session_registry import write_session_meta
    from agentic_studio.workflows.chat_runtime import build_capability_tools

    tools, closers = build_capability_tools(
        skills_root, spec.workspace_root, spec.model, caps, full_body=False, mounts=spec.mounts
    )
    tool_list = list(tools) + list(extra_tools or [])  # 运行期工具（如 swarm spawn_agent）
    if spec.enable_web:
        from agentic_studio.infra.web import make_web_tools

        tool_list += make_web_tools()
    mounts = {"/skills": str(skills_root)}
    if spec.corpus_dir:
        mounts["/corpus"] = spec.corpus_dir
    mounts.update(spec.mounts)  # 额外只读挂载（folders/files；热加载经 apply_resource_delta 增减）
    write_session_meta(spec.workspace_root, spec.session_id, plugin=",".join(spec.units))
    return _construct(
        session_id=spec.session_id,
        workspace_root=spec.workspace_root,
        model=spec.model,
        tools=tool_list,
        allow_exec=spec.allow_exec,  # 闸3：默认 deny；用户可经设置显式开（自负 .env 密钥风险）
        skills_mounts=mounts,
        system_prompt=system_prompt or prompts.load("runtime_sys"),
        db_registry=build_db_registry(spec.db_specs),
        checkpointer=make_sqlite_checkpointer(spec.workspace_root),
        closers=closers,
    )


def build_chat_session(
    workspace_root: str,
    model: str = DEFAULT_MODEL,
    *,
    skills_root: str,
    capabilities: Sequence[str] = ("grounded-writing",),
    corpus_dir: str | None = None,
    session_id: str = "chat",
    system_prompt: str | None = None,
    extra_tools: Sequence[Any] | None = None,
    enable_web: bool = False,
) -> SessionEngine:
    """通用 runtime 对话会话——薄封装：构造 SessionSpec 并走统一 `build()`，不绑死 plugin。

    历史入口，保持原签名（`enable_web` 为默认关的新增项）；装配逻辑（围栏/挂载/执行档分派）
    全在 `build()`。
    """
    spec = SessionSpec(
        session_id=session_id,
        workspace_root=workspace_root,
        units=list(capabilities),
        model=model,
        corpus_dir=corpus_dir,
        enable_web=enable_web,
    )
    return build(
        spec, skills_root=skills_root, extra_tools=extra_tools, system_prompt=system_prompt
    )


def reconfigure_session(
    old_engine: SessionEngine,
    spec: SessionSpec,
    *,
    skills_root: str,
    registry: UnitRegistry | None = None,
    extra_tools: Sequence[Any] | None = None,
    system_prompt: str | None = None,
    **delta: Any,
) -> tuple[SessionSpec, SessionEngine]:
    """对话中热加载/卸载资源：算新 spec → 关旧引擎 → `build()` 重建（同 session_id → 续线程不断）。

    `**delta` 透传 `apply_resource_delta`（add_mounts/remove_mounts/add_db/remove_db/corpus_dir）。
    返回 (新 spec, 新 engine)；调用方替换持有的 spec 与 engine。**勿在回合运行中途调用**——
    须在回合之间（旧引擎空闲）热重配。
    """
    new_spec = apply_resource_delta(spec, **delta)
    try:
        old_engine.close()  # 关旧引擎：释放旧 DB 池/挂载（线程态已落 SqliteSaver，不丢）
    except Exception:  # noqa: BLE001
        pass
    new_engine = build(
        new_spec, skills_root=skills_root, registry=registry,
        extra_tools=extra_tools, system_prompt=system_prompt,
    )
    return new_spec, new_engine
