"""P3：冲突检测 + swarm 快照/恢复（infra/swarm）—— 确定性单测，不需 LLM。"""

from agentic_studio.infra.soft_interrupt import Inbox
from agentic_studio.infra.swarm import (
    FileTouchTracker,
    SwarmRuntime,
    VersionedPlan,
)
from agentic_studio.infra.swarm.plan import Task


class FakeAgent:
    def __init__(self) -> None:
        self.inbox = Inbox()

    def post_message(self, text: str, *, urgent: bool = False, source: str = "") -> None:
        self.inbox.post(text, urgent=urgent, source=source)


def _rt() -> SwarmRuntime:
    return SwarmRuntime(base_dir=".", skills_root=".", model="x")  # 不开真会话


def test_file_touch_tracker():
    t = FileTouchTracker()
    assert t.touch("a", "f") == []  # 首次无冲突
    assert t.touch("a", "f") == []  # 同 agent 再碰不算冲突
    assert t.touch("b", "f") == ["a"]  # b 碰 a 碰过的 → 冲突方 a
    assert t.touchers("f") == {"a", "b"}


def test_note_touch_dms_both_parties():
    rt = _rt()
    a, b = FakeAgent(), FakeAgent()
    rt.registry.register("a", handle=a, swarm_id="s")
    rt.registry.register("b", handle=b, swarm_id="s")
    assert rt.note_touch("a", "f") == []
    assert rt.note_touch("b", "f") == ["a"]  # 检出冲突
    assert a.inbox.pending() and b.inbox.pending()  # 双方都收到告警


def test_snapshot_restore_roundtrip():
    rt = _rt()
    rt.registry.register("r", handle=FakeAgent(), swarm_id="r", depth=0)
    rt.registry.register(
        "r-c0", handle=FakeAgent(), swarm_id="r", parent_id="r", depth=1, lifecycle="completed"
    )
    p = VersionedPlan(swarm_id="r", coordinator_id="r")
    p.propose([Task(id="r-c0", scope="task", owner="r-c0", status="done")], by="r")
    rt.plans["r"] = p

    snap = rt.snapshot()
    rt2 = _rt()
    rt2.restore(snap, reopen=False)  # 纯数据恢复（不开真会话）

    e = rt2.registry.get("r-c0")
    assert e.lifecycle == "completed" and e.depth == 1 and e.parent_id == "r"
    assert rt2.plans["r"].tasks["r-c0"].status == "done"
    assert rt2.plans["r"].version == p.version
