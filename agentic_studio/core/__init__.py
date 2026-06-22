"""core/ — 稳定数据契约（产品语义层）。

纯 Pydantic v2，零 infra 依赖。对应架构文档 §5「核心数据契约」与 §6。
"""

from agentic_studio.core.index import IndexEntry
from agentic_studio.core.judgment import JudgmentItem
from agentic_studio.core.state import Session, SessionState, Turn, TurnDecision
from agentic_studio.core.task import ResearchBrief, ResearchScope, TaskSpec
from agentic_studio.core.unit import (
    ExecutionMode,
    ResourceNeed,
    SessionSpec,
    UnitEntry,
    UnitKind,
    UnitManifest,
    UnitRegistry,
)

__all__ = [
    # index
    "IndexEntry",
    # judgment
    "JudgmentItem",
    # task
    "TaskSpec",
    "ResearchScope",
    "ResearchBrief",  # deepresearch 输入 schema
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
]
