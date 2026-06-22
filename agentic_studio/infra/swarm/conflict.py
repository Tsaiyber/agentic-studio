"""乐观无锁下的冲突检测（multi-agent.md §2.6 / §6 纪律 4）。

记录「哪个 agent 碰过 workspace 里哪个文件」；当另一个 agent 也碰同一文件 → 检出冲突。
不加锁——只把告警软中断给涉及双方，让它们直接协商（swarm 的乐观哲学）。
"""

from __future__ import annotations

import threading


class FileTouchTracker:
    """path → 碰过它的 agent 集合。线程安全。"""

    def __init__(self) -> None:
        self._touch: dict[str, set[str]] = {}
        self._lock = threading.Lock()

    def touch(self, agent_id: str, path: str) -> list[str]:
        """登记 agent 碰了 path；返回**此前也碰过它的其它 agent**（= 冲突方）。"""
        with self._lock:
            agents = self._touch.setdefault(path, set())
            others = sorted(a for a in agents if a != agent_id)
            agents.add(agent_id)
            return others

    def touchers(self, path: str) -> set[str]:
        with self._lock:
            return set(self._touch.get(path, ()))
