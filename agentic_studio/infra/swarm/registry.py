"""agent 运行期注册表 + 受控 spawn + 通信（multi-agent.md §2.2-2.4）。

server 持有一张活 agent 表（父边 / 深度 / swarm_id / lifecycle）。spawn 受**深度封顶**
（第 4 道权限围栏，runaway spawn 是头号风险）。通信经各 agent 的 soft-interrupt inbox 投递
——handle 只需鸭子类型 `.post_message(text, *, source=...)`（= DeepAgentsSession）。
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any

DEFAULT_MAX_DEPTH = 5

# 生命周期状态（借 jcode swarm）
LIFECYCLE = (
    "spawned", "ready", "running", "blocked",
    "completed", "failed", "stopped", "crashed",
)


class SpawnDenied(Exception):
    """spawn 被围栏拒绝（深度超限等）。"""


@dataclass
class AgentEntry:
    session_id: str
    swarm_id: str
    parent_id: str | None = None
    depth: int = 0
    lifecycle: str = "ready"
    handle: Any = None  # 有 .post_message(text, *, source=) 的对象（DeepAgentsSession）
    meta: dict = field(default_factory=dict)


@dataclass
class AgentRegistry:
    """全 swarm 的活 agent 登记处。线程安全。"""

    max_depth: int = DEFAULT_MAX_DEPTH
    _agents: dict[str, AgentEntry] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def register(
        self,
        session_id: str,
        *,
        handle: Any = None,
        swarm_id: str | None = None,
        parent_id: str | None = None,
        depth: int | None = None,
        lifecycle: str = "ready",
    ) -> AgentEntry:
        """登记 agent；depth/swarm_id 缺省从 parent 继承（root: depth 0、swarm_id=自身）。"""
        with self._lock:
            parent = self._agents.get(parent_id) if parent_id else None
            if depth is None:
                depth = (parent.depth + 1) if parent else 0
            if swarm_id is None:
                swarm_id = parent.swarm_id if parent else session_id
            entry = AgentEntry(
                session_id=session_id, swarm_id=swarm_id, parent_id=parent_id,
                depth=depth, lifecycle=lifecycle, handle=handle,
            )
            self._agents[session_id] = entry
            return entry

    def get(self, sid: str) -> AgentEntry | None:
        return self._agents.get(sid)

    def list(self, swarm_id: str | None = None) -> list[AgentEntry]:
        with self._lock:  # 锁内取快照：spawn 在后台线程 register，迭代不能裸读 dict
            agents = list(self._agents.values())
        return [e for e in agents if swarm_id is None or e.swarm_id == swarm_id]

    def children(self, sid: str) -> list[AgentEntry]:
        with self._lock:
            agents = list(self._agents.values())
        return [e for e in agents if e.parent_id == sid]

    def subtree(self, sid: str) -> list[str]:
        """sid 拥有的子树（含自身）——「只能停自己 spawn 的子树」用。"""
        out: list[str] = []
        stack = [sid]
        while stack:
            cur = stack.pop()
            out.append(cur)
            stack.extend(c.session_id for c in self.children(cur))
        return out

    def set_lifecycle(self, sid: str, state: str) -> None:
        with self._lock:
            e = self._agents.get(sid)
            if e is not None:
                e.lifecycle = state

    def can_spawn(self, parent_id: str | None) -> bool:
        """父在 max_depth 之内才允许再 spawn（封顶 = 第 4 围栏）。"""
        p = self._agents.get(parent_id) if parent_id else None
        if p is None:
            return True  # 未登记的 root → 视作 depth 0
        return p.depth < self.max_depth

    def dm(self, to_id: str, text: str, *, source: str = "") -> bool:
        """私信：post 到目标 inbox。目标不存在/不可达返回 False。"""
        e = self._agents.get(to_id)
        if e is None or e.handle is None:
            return False
        e.handle.post_message(text, source=source or "dm")
        return True

    def broadcast(
        self, swarm_id: str, text: str, *, source: str = "", exclude: tuple[str, ...] = ()
    ) -> int:
        """向同 swarm 所有 agent 广播（除 exclude）。返回送达数。"""
        n = 0
        for e in self.list(swarm_id):
            if e.session_id in exclude or e.handle is None:
                continue
            e.handle.post_message(text, source=source or "broadcast")
            n += 1
        return n

    def unregister(self, sid: str) -> None:
        with self._lock:
            self._agents.pop(sid, None)
