"""core/ — 稳定数据契约（产品语义层）。

纯 Pydantic v2，零 infra 依赖。对应架构文档 §5「核心数据契约」与 §6。
"""

from agentic_studio.core.index import IndexEntry
from agentic_studio.core.judgment import JudgmentItem
from agentic_studio.core.state import Session, SessionState, Turn, TurnDecision
from agentic_studio.core.task import ResearchScope, TaskSpec
from agentic_studio.core.unit import (
    ExecutionMode,
    ResourceNeed,
    SessionSpec,
    UnitEntry,
    UnitKind,
    UnitManifest,
    UnitRegistry,
)
from agentic_studio.core.workflow import GroundedWriteRequest, ResearchBrief

__all__ = [
    # index
    "IndexEntry",
    # judgment
    "JudgmentItem",
    # task
    "TaskSpec",
    "ResearchScope",
    # state
    "Session",
    "SessionState",
    "Turn",
    "TurnDecision",
    # unit(功能承载契约,harness.md §6/§7/§21)
    "UnitKind",
    "ExecutionMode",
    "ResourceNeed",
    "UnitManifest",
    "UnitEntry",
    "UnitRegistry",
    "SessionSpec",
    # workflow 输入 schema（注册表已统一到 core.unit.UnitRegistry）
    "ResearchBrief",
    "GroundedWriteRequest",
]
