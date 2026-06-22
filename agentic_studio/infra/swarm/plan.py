"""共享 VersionedPlan（multi-agent.md §2.5）：每 swarm 一个、**coordinator 单写**。

借 jcode swarm：propose/approve/assign 只 coordinator 能做（单写者，防共享 plan 不一致）；
任务状态由 owner 或 coordinator 改。deps 满足才 ready。可快照供 reload/崩溃恢复。
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field

TASK_STATUS = ("queued", "running", "done", "blocked", "failed")


class PlanError(Exception):
    """plan 操作被拒（非 coordinator 改、未知任务、非法状态等）。"""


@dataclass
class Task:
    id: str
    scope: str
    owner: str | None = None
    status: str = "queued"
    deps: list[str] = field(default_factory=list)


@dataclass
class VersionedPlan:
    swarm_id: str
    coordinator_id: str
    version: int = 0
    tasks: dict[str, Task] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def _require_coordinator(self, by: str) -> None:
        if by != self.coordinator_id:
            raise PlanError(f"只有 coordinator（{self.coordinator_id}）能改 plan，拒绝 {by}")

    def propose(self, tasks: list[Task], *, by: str) -> int:
        """coordinator 提交/合并任务（按 id upsert），bump version。返回新版本号。"""
        self._require_coordinator(by)
        with self._lock:
            for t in tasks:
                self.tasks[t.id] = t
            self.version += 1
            return self.version

    def assign(self, task_id: str, owner: str, *, by: str) -> int:
        """coordinator 指派任务给某 agent。"""
        self._require_coordinator(by)
        with self._lock:
            t = self.tasks.get(task_id)
            if t is None:
                raise PlanError(f"未知任务 {task_id}")
            t.owner = owner
            self.version += 1
            return self.version

    def set_status(self, task_id: str, status: str, *, by: str) -> None:
        """owner 或 coordinator 改任务状态。"""
        if status not in TASK_STATUS:
            raise PlanError(f"非法状态 {status}")
        with self._lock:
            t = self.tasks.get(task_id)
            if t is None:
                raise PlanError(f"未知任务 {task_id}")
            if by != self.coordinator_id and by != t.owner:
                raise PlanError(f"只有 owner/coordinator 能改 {task_id} 状态，拒绝 {by}")
            t.status = status

    def ready_tasks(self) -> list[Task]:
        """queued 且依赖全 done 的任务（可调度）。"""
        with self._lock:  # 锁内取快照：与并发 propose/set_status 隔离
            tasks = list(self.tasks.values())
        done = {t.id for t in tasks if t.status == "done"}
        return [t for t in tasks if t.status == "queued" and all(d in done for d in t.deps)]

    def snapshot(self) -> dict:
        """可序列化快照（恢复用，multi-agent.md §2.6）。"""
        with self._lock:
            tasks = list(self.tasks.values())
        return {
            "swarm_id": self.swarm_id,
            "coordinator_id": self.coordinator_id,
            "version": self.version,
            "tasks": [vars(t) for t in tasks],
        }

    @classmethod
    def from_snapshot(cls, snap: dict) -> VersionedPlan:
        """从 snapshot() 的 dict 重建（reload/崩溃恢复用）。"""
        p = cls(
            swarm_id=snap["swarm_id"],
            coordinator_id=snap["coordinator_id"],
            version=snap.get("version", 0),
        )
        for td in snap.get("tasks", []):
            p.tasks[td["id"]] = Task(
                id=td["id"], scope=td.get("scope", ""), owner=td.get("owner"),
                status=td.get("status", "queued"), deps=list(td.get("deps", [])),
            )
        return p
