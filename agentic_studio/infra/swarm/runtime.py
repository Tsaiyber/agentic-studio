"""SwarmRuntime（multi-agent.md §2.3/§2.5）：把注册表 + spawn + 完成报告接成能跑的动态多 agent。

`runtime.spawn`：建一个新子会话 + 用 scope 作初始 prompt 在后台跑一整回合 + 完成后把报告软中断
回父。子 agent 自己也带 spawn 工具 → 递归（受深度封顶）。确定性 fanout 不受影响，仍可被当工具调。
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from langchain_core.tools import tool

from agentic_studio.infra.swarm.conflict import FileTouchTracker
from agentic_studio.infra.swarm.plan import Task, VersionedPlan
from agentic_studio.infra.swarm.registry import AgentRegistry, SpawnDenied
from agentic_studio.infra.swarm.worktree import WorktreeManager


class SwarmRuntime:
    """一个 swarm 的运行期：建/登记成员、受控 spawn-and-run、完成报告回传。"""

    def __init__(
        self,
        *,
        base_dir: str,
        skills_root: str,
        model: str,
        capabilities: tuple[str, ...] = (),
        corpus_dir: str | None = None,
        max_depth: int = 5,
        worktree_repo: str | None = None,
    ) -> None:
        self.registry = AgentRegistry(max_depth=max_depth)
        self.base_dir = base_dir
        self.skills_root = skills_root
        self.model = model
        self.capabilities = list(capabilities)
        self.corpus_dir = corpus_dir
        self._threads: list[threading.Thread] = []
        self.plans: dict[str, VersionedPlan] = {}  # swarm_id → 共享任务计划（coordinator 单写）
        self._conflicts = FileTouchTracker()  # 无锁冲突检测（multi-agent.md §2.6）
        # 可选：在某 git repo 上做 worktree-per-scope 隔离（isolated spawn 用）
        self.worktrees = WorktreeManager(worktree_repo) if worktree_repo else None
        self._isolated: set[str] = set()  # 在 worktree 里跑的子 agent id
        self._spawn_lock = threading.Lock()
        self._spawn_counts: dict[str, int] = {}  # parent_id → 已派生数（原子分配 child_id，防撞）

    def _workspace(self, sid: str) -> str:
        return str(Path(self.base_dir) / f"write-{sid}")

    def open_root(self, session_id: str) -> Any:
        """建并登记 root（coordinator）会话；swarm_id = 自身 id；建共享 plan。"""
        self.plans[session_id] = VersionedPlan(swarm_id=session_id, coordinator_id=session_id)
        return self._build(session_id, parent_id=None, swarm_id=session_id)

    def _open_session(self, session_id: str, *, workspace: str | None = None) -> Any:
        """建一个会话（不登记）；同 id+workspace → SqliteSaver 恢复其线程态（续跑/恢复用）。
        workspace 可覆盖（worktree 隔离时指向 worktree 路径）。"""
        from agentic_studio.session import build_chat_session

        return build_chat_session(
            workspace or self._workspace(session_id), self.model, skills_root=self.skills_root,
            capabilities=self.capabilities, corpus_dir=self.corpus_dir,
            session_id=session_id, extra_tools=self._tools_for(session_id),
        )

    def _build(
        self, session_id: str, *, parent_id: str | None, swarm_id: str, workspace: str | None = None
    ) -> Any:
        sess = self._open_session(session_id, workspace=workspace)
        self.registry.register(session_id, handle=sess, parent_id=parent_id, swarm_id=swarm_id)
        return sess

    def _tools_for(self, self_id: str) -> list:
        """绑定到 self_id 的 swarm 工具（spawn 会真正建+跑子 agent）。"""

        @tool
        def spawn_agent(scope: str, isolated: bool = False) -> str:
            """派生一个子 agent 去完成 scope 描述的子任务（受深度上限）。它会自动运行，完成后把
            报告发回给你。isolated=True：在独立 git worktree 里干（需 swarm 配 worktree_repo），
            完成后自动集成回基线。返回子 agent id。"""
            try:
                cid = self.spawn(self_id, scope, isolated=isolated)
            except SpawnDenied as e:
                return f"派生被拒：{e}"
            return f"已派生 {cid}（自动运行中，完成后报告会发回给你）"

        @tool
        def send_message(to: str, text: str) -> str:
            """给某个 agent（按 id）发私信，下次安全点送达、不打断其工作。"""
            ok = self.registry.dm(to, text, source=self_id)
            return "已发送" if ok else f"目标 {to} 不存在或不可达"

        @tool
        def list_agents() -> str:
            """列出本 swarm 的 agent（id / 深度 / 状态）。"""
            me = self.registry.get(self_id)
            sid = me.swarm_id if me else self_id
            rows = [f"{e.session_id}  d{e.depth}  {e.lifecycle}" for e in self.registry.list(sid)]
            return "\n".join(rows) or "（无）"

        @tool
        def plan_status() -> str:
            """查看本 swarm 的共享任务计划（任务 / 状态 / owner）。"""
            me = self.registry.get(self_id)
            sid = me.swarm_id if me else self_id
            plan = self.plans.get(sid)
            if plan is None or not plan.tasks:
                return "（计划为空）"
            rows = [
                f"  {t.id}  [{t.status}]  owner={t.owner}  {t.scope[:40]}"
                for t in plan.tasks.values()
            ]
            return f"plan v{plan.version}：\n" + "\n".join(rows)

        return [spawn_agent, send_message, list_agents, plan_status]

    def spawn(self, parent_id: str, scope: str, *, isolated: bool = False) -> str:
        """受控 spawn-and-run：深度封顶 → 建子会话 → 后台跑一回合 → 完成报告回父。返回子 id。

        isolated=True 且 swarm 配了 worktree_repo 时，子 agent 在独立 git worktree 里干，
        完成后自动 commit + 集成回基线（multi-agent.md §2.6）。
        """
        if not self.registry.can_spawn(parent_id):
            raise SpawnDenied(f"spawn 深度超限（max_depth={self.registry.max_depth}）")
        parent = self.registry.get(parent_id)
        swarm_id = parent.swarm_id if parent else parent_id
        with self._spawn_lock:  # 原子分配 child_id（并发同父 spawn 不撞）
            n = self._spawn_counts.get(parent_id, 0)
            self._spawn_counts[parent_id] = n + 1
        child_id = f"{parent_id}-c{n}"
        workspace = None
        if isolated and self.worktrees is not None:
            workspace = self.worktrees.create(child_id, root=str(Path(self.base_dir) / "worktrees"))
            self._isolated.add(child_id)
        self._build(child_id, parent_id=parent_id, swarm_id=swarm_id, workspace=workspace)
        self.registry.set_lifecycle(child_id, "running")
        plan = self.plans.get(swarm_id)  # 把子任务记进共享 plan（系统以 coordinator 身份写）
        if plan is not None:
            plan.propose(
                [Task(id=child_id, scope=scope, owner=child_id, status="running")],
                by=plan.coordinator_id,
            )
        t = threading.Thread(
            target=self._run_and_report, args=(child_id, parent_id, scope), daemon=True
        )
        t.start()
        self._threads.append(t)
        return child_id

    def _run_and_report(self, child_id: str, parent_id: str | None, scope: str) -> None:
        child = self.registry.get(child_id)
        ok = True
        try:
            chunks: list[str] = []
            for ev in child.handle.prompt(scope):
                if ev.type == "text_delta":
                    chunks.append(ev.text)
                elif ev.type == "error":
                    chunks.append(f"[error] {ev.text}")
            report = "".join(chunks).strip() or "（无文本输出）"
        except Exception as e:  # noqa: BLE001 —— 失败也要回报，不静默
            report = f"[失败] {type(e).__name__}: {e}"
            ok = False
        self.registry.set_lifecycle(child_id, "completed" if ok else "failed")
        plan = self.plans.get(child.swarm_id) if child else None  # 更新共享 plan 任务状态
        if plan is not None and child_id in plan.tasks:
            plan.set_status(child_id, "done" if ok else "failed", by=plan.coordinator_id)
        if child_id in self._isolated and self.worktrees is not None:  # 隔离子：提交+集成回基线
            try:
                if self.worktrees.commit_all(child_id, f"swarm {child_id}"):
                    self.worktrees.integrate(child_id)
            except Exception:  # noqa: BLE001 —— 集成失败不毁回报
                pass
            self.worktrees.remove(child_id)
            self._isolated.discard(child_id)
        if parent_id:  # 完成报告软中断回父（jcode 完成报告策略）
            self.registry.dm(parent_id, f"子 agent {child_id} 完成报告：{report}", source=child_id)

    def note_touch(self, agent_id: str, path: str) -> list[str]:
        """登记 agent 改了 workspace 文件 path；冲突则软中断告警双方（无锁），返回冲突方。"""
        others = self._conflicts.touch(agent_id, path)
        for o in others:
            note = f"冲突：{agent_id} 与 {o} 都在改 {path}，请直接协商（无锁）。"
            self.registry.dm(o, note, source="conflict")
            self.registry.dm(agent_id, note, source="conflict")
        return others

    def snapshot(self) -> dict:
        """运行期快照（registry 数据 + plans）。handle 不可序列化，恢复时按 id 重开会话。"""
        return {
            "agents": [
                {
                    "session_id": e.session_id, "parent_id": e.parent_id,
                    "swarm_id": e.swarm_id, "depth": e.depth, "lifecycle": e.lifecycle,
                }
                for e in self.registry.list()
            ],
            "plans": {sid: p.snapshot() for sid, p in self.plans.items()},
        }

    def restore(self, snap: dict, *, reopen: bool = True) -> None:
        """从 snapshot() 重建 plans + registry。reopen=True 按 id 重开会话（SqliteSaver 续线程态）；
        False 只重建数据（handle=None，测试/检视）。按 depth 升序保证父先于子登记。"""
        self.plans = {
            sid: VersionedPlan.from_snapshot(s) for sid, s in snap.get("plans", {}).items()
        }
        for a in sorted(snap.get("agents", []), key=lambda x: x["depth"]):
            handle = self._open_session(a["session_id"]) if reopen else None
            self.registry.register(
                a["session_id"], handle=handle, swarm_id=a["swarm_id"],
                parent_id=a["parent_id"], depth=a["depth"], lifecycle=a["lifecycle"],
            )

    def join(self, timeout: float | None = None) -> None:
        for t in list(self._threads):
            t.join(timeout)

    def close(self) -> None:
        for e in self.registry.list():
            try:
                e.handle.close()
            except Exception:  # noqa: BLE001
                pass
