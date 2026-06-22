"""动态 swarm 运行期（multi-agent.md §2）：注册表 + 受控 spawn + 通信。

与确定性 fanout（infra/research/fanout.py）并存、不替代：fanout 是有界可复现的 map-reduce
（research grounding），swarm 是开放式协作的外层；swarm agent 可把 fanout 当有界工具调。
"""

from agentic_studio.infra.swarm.conflict import FileTouchTracker
from agentic_studio.infra.swarm.plan import PlanError, Task, VersionedPlan
from agentic_studio.infra.swarm.registry import (
    DEFAULT_MAX_DEPTH,
    AgentEntry,
    AgentRegistry,
    SpawnDenied,
    spawn_child,
)
from agentic_studio.infra.swarm.runtime import SwarmRuntime
from agentic_studio.infra.swarm.tools import make_swarm_tools
from agentic_studio.infra.swarm.worktree import WorktreeError, WorktreeManager

__all__ = [
    "AgentEntry",
    "AgentRegistry",
    "SpawnDenied",
    "spawn_child",
    "make_swarm_tools",
    "SwarmRuntime",
    "VersionedPlan",
    "Task",
    "PlanError",
    "FileTouchTracker",
    "WorktreeManager",
    "WorktreeError",
    "DEFAULT_MAX_DEPTH",
]
