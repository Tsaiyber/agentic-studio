"""把 TaskSpec 装配成一个 SessionEngine（架构 §5.1）。

v0.1 用 deepagents 引擎（B1a）。换裸 LangGraph（B1b）只需在此换一个引擎实现，
业务侧（cli/tools/skills）不动——因为返回类型是 infra.session.SessionEngine Protocol。
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from agentic_studio.core import TaskSpec
from agentic_studio.core.unit import ExecutionMode, SessionSpec, UnitKind, UnitRegistry
from agentic_studio.infra.session import SessionEngine

DEFAULT_MODEL = "deepseek:deepseek-chat"

# 执行档严格度（取所挂功能里最严的一档来分派引擎，platform §8/§10）
_STRICTNESS = {ExecutionMode.AUTONOMOUS: 0, ExecutionMode.GUARDED: 1, ExecutionMode.SCRIPTED: 2}


def resolve_units(units: list[str], registry: UnitRegistry) -> tuple[list[str], ExecutionMode]:
    """展开功能单位 → (去重的 capability 名列表, 最严执行档)。

    workflow 的 composes 递归并入；capability 直接计入；plugin 不在 units 里解析（经 `@plugin`
    消息引用，platform §7）。未知单位由 registry.get 抛 KeyError。
    """
    caps: list[str] = []
    seen: set[str] = set()
    mode = ExecutionMode.AUTONOMOUS

    def _add(name: str) -> None:
        nonlocal mode
        m = registry.get(name).manifest
        if _STRICTNESS[m.execution_mode] > _STRICTNESS[mode]:
            mode = m.execution_mode
        if m.kind is UnitKind.WORKFLOW:
            for c in m.composes:
                _add(c)
        elif m.kind is UnitKind.CAPABILITY and name not in seen:
            seen.add(name)
            caps.append(name)

    for u in units:
        _add(u)
    return caps, mode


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

    - db_specs=[(alias, dsn), ...]：每个库挂为只读 /db/<alias>。
    - skills_dir：仓库内 skill 源目录，只读挂为 /skills 并加入 create_deep_agent(skills=…)。
    - enable_web：追加 Tavily web 搜索/抓取工具（缺 key 时静默跳过）。
    """
    # 延迟 import：只有真正建会话时才拉起 deepagents/mirage（重依赖）。
    from agentic_studio.infra.deepagents_engine import DeepAgentsSession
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

    return DeepAgentsSession(
        session_id=task.task_id,
        workspace_root=task.workspace_path,
        model=model,
        tools=tool_list,
        skills=skills_sources or None,
        skills_mounts=skills_mounts or None,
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
    - 执行档：autonomous / guarded 走 deepagents 默认循环；**scripted 暂无消费者 →
      NotImplementedError**（不预建私有子图引擎，roadmap C1）。
    - 权限围栏（platform §8.2）：闸1 挂载集=仅注入已解析单位的工具；闸3 sandbox=allow_exec
      默认 deny（不给裸命令执行，防经子进程绕过安全中介）。
    - /skills、/corpus 只读挂载；持久线程态 SqliteSaver；closers 传引用（运行中登记的关闭器
      也在 close 时执行）。写 .session.json 记产品语义。
    """
    reg = registry
    if reg is None:
        from agentic_studio.workflows.chat_runtime import DEFAULT_UNIT_REGISTRY

        reg = DEFAULT_UNIT_REGISTRY
    caps, mode = resolve_units(spec.units, reg)
    if mode is ExecutionMode.SCRIPTED:
        raise NotImplementedError(
            f"units={spec.units} 含 scripted 档：graph_factory 私有子图尚无消费者（roadmap C1）。"
        )

    # 解析通过 → 拉起重依赖构造引擎（保持 build.py 的延迟 import 纪律）
    from agentic_studio import prompts
    from agentic_studio.infra.deepagents_engine import (
        DeepAgentsSession,
        make_sqlite_checkpointer,
    )
    from agentic_studio.infra.resources import build_db_registry
    from agentic_studio.infra.session_registry import write_session_meta
    from agentic_studio.workflows.chat_runtime import build_capability_tools

    tools, closers = build_capability_tools(
        skills_root, spec.workspace_root, spec.model, caps, full_body=False
    )
    tool_list = list(tools) + list(extra_tools or [])  # 运行期工具（如 swarm spawn_agent）
    if spec.enable_web:
        from agentic_studio.infra.web import make_web_tools

        tool_list += make_web_tools()
    mounts = {"/skills": str(skills_root)}
    if spec.corpus_dir:
        mounts["/corpus"] = spec.corpus_dir
    write_session_meta(spec.workspace_root, spec.session_id, plugin=",".join(spec.units))
    return DeepAgentsSession(
        session_id=spec.session_id,
        workspace_root=spec.workspace_root,
        model=spec.model,
        tools=tool_list,
        system_prompt=system_prompt or prompts.load("runtime_sys"),
        skills_mounts=mounts,
        checkpointer=make_sqlite_checkpointer(spec.workspace_root),
        allow_exec=False,  # 闸3：默认 deny
        db_registry=build_db_registry(spec.db_specs),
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
) -> SessionEngine:
    """通用 runtime 对话会话——薄封装：构造 SessionSpec 并走统一 `build()`，不绑死 plugin。

    历史入口，保持原签名；装配逻辑（围栏/挂载/执行档分派）全在 `build()`。
    """
    spec = SessionSpec(
        session_id=session_id,
        workspace_root=workspace_root,
        units=list(capabilities),
        model=model,
        corpus_dir=corpus_dir,
    )
    return build(
        spec, skills_root=skills_root, extra_tools=extra_tools, system_prompt=system_prompt
    )
