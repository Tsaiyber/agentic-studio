"""共享 VersionedPlan（infra/swarm/plan.py）—— 确定性单测，验单写 + 状态 + 依赖。"""

import pytest

from agentic_studio.infra.swarm.plan import PlanError, Task, VersionedPlan


def _plan():
    return VersionedPlan(swarm_id="s", coordinator_id="coord")


def test_propose_single_writer():
    p = _plan()
    v = p.propose([Task(id="t1", scope="A"), Task(id="t2", scope="B")], by="coord")
    assert v == 1 and set(p.tasks) == {"t1", "t2"}
    with pytest.raises(PlanError):  # 非 coordinator 不能 propose
        p.propose([Task(id="t3", scope="C")], by="worker")


def test_assign_single_writer():
    p = _plan()
    p.propose([Task(id="t1", scope="A")], by="coord")
    p.assign("t1", "w1", by="coord")
    assert p.tasks["t1"].owner == "w1"
    with pytest.raises(PlanError):  # 非 coordinator 不能 assign
        p.assign("t1", "w2", by="w1")
    with pytest.raises(PlanError):  # 未知任务
        p.assign("nope", "w1", by="coord")


def test_set_status_owner_or_coordinator():
    p = _plan()
    p.propose([Task(id="t1", scope="A", owner="w1")], by="coord")
    p.set_status("t1", "running", by="w1")  # owner 可
    assert p.tasks["t1"].status == "running"
    p.set_status("t1", "done", by="coord")  # coordinator 可
    with pytest.raises(PlanError):  # 旁人不可
        p.set_status("t1", "failed", by="stranger")
    with pytest.raises(PlanError):  # 非法状态
        p.set_status("t1", "bogus", by="coord")


def test_ready_tasks_respects_deps():
    p = _plan()
    p.propose(
        [Task(id="a", scope="A"), Task(id="b", scope="B", deps=["a"])],
        by="coord",
    )
    assert {t.id for t in p.ready_tasks()} == {"a"}  # b 依赖 a，未就绪
    p.set_status("a", "done", by="coord")
    assert {t.id for t in p.ready_tasks()} == {"b"}  # a 完成 → b 就绪


def test_snapshot():
    p = _plan()
    p.propose([Task(id="t1", scope="A")], by="coord")
    snap = p.snapshot()
    assert snap["version"] == 1 and snap["coordinator_id"] == "coord"
    assert snap["tasks"][0]["id"] == "t1"
