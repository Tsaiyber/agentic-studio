"""把 TaskSpec 装配成一个 SessionEngine（架构 §5.1）。

v0.1 用 deepagents 引擎（B1a）。换裸 LangGraph（B1b）只需在此换一个引擎实现，
业务侧（cli/tools/skills）不动——因为返回类型是 infra.session.SessionEngine Protocol。
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from agentic_studio.core import TaskSpec
from agentic_studio.infra.session import SessionEngine

DEFAULT_MODEL = "deepseek:deepseek-chat"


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
