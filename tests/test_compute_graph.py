"""计算图（core/compute_plan.py + infra/compute_graph.py）—— 确定性单测，无 LLM。

锁住：DAG 校验（重复 id / 未知依赖 / 环）、谓词、并行分支、条件分支、循环收敛与上限、
检查点跨进程恢复、指纹驱动的增量重跑、取消。
"""

import json
import time

import pytest

from agentic_studio.core.compute_plan import ComputePlan, ComputeStep, Predicate, Repeat
from agentic_studio.infra.compute_graph import GRAPH_TERMINAL, ComputeGraph

# 便捷代码片段
WRITE_OK = (
    "import json\n"
    "json.dump({{'ok': {ok}}}, open('outputs/flag.json','w',encoding='utf-8'))\n"
)


def _drive(g: ComputeGraph, gid: str, seconds: float = 30.0) -> dict:
    """poll 驱动：反复 advance 直到终态（这正是引擎/agent 的用法）。"""
    deadline = time.time() + seconds
    st = g.status(gid)
    while st["state"] not in GRAPH_TERMINAL and time.time() < deadline:
        time.sleep(0.15)
        st = g.status(gid)
    assert st["state"] in GRAPH_TERMINAL, f"图未终结：{st}"
    return st


# ── 契约：坏图在提交期就被拒 ──


def test_plan_rejects_duplicate_ids():
    p = ComputePlan(steps=[ComputeStep(id="a", code="1"), ComputeStep(id="a", code="2")])
    with pytest.raises(ValueError, match="重复"):
        p.validate_dag()


def test_plan_rejects_unknown_need():
    p = ComputePlan(steps=[ComputeStep(id="a", code="1", needs=["ghost"])])
    with pytest.raises(ValueError, match="不存在的步骤"):
        p.validate_dag()


def test_plan_rejects_cycle():
    p = ComputePlan(steps=[
        ComputeStep(id="a", code="1", needs=["b"]),
        ComputeStep(id="b", code="2", needs=["a"]),
    ])
    with pytest.raises(ValueError, match="环"):
        p.validate_dag()


def test_predicate_requires_exactly_one_operator():
    with pytest.raises(ValueError, match="一个比较算子"):
        Predicate(step="a", file="f.json", key="k")
    with pytest.raises(ValueError, match="一个比较算子"):
        Predicate(step="a", file="f.json", key="k", lt=1, gt=0)


def test_predicate_check_semantics():
    p = Predicate(step="a", file="f.json", key="err", lt=0.01)
    assert p.check({"err": 0.005}) is True
    assert p.check({"err": 0.5}) is False
    assert p.check({}) is False              # fail-closed：字段缺失＝不成立
    assert p.check({"err": "nan-ish"}) is False


# ── 顺序 + 上游产物投放 ──


def test_linear_graph_passes_outputs_downstream(tmp_path):
    g = ComputeGraph(str(tmp_path))
    plan = ComputePlan(name="linear", steps=[
        ComputeStep(id="gen", code="open('outputs/v.txt','w',encoding='utf-8').write('21')\n"),
        ComputeStep(
            id="double", needs=["gen"],
            # 上游产物落在 inputs/<上游step>/ 下
            code=("v=int(open('inputs/gen/v.txt',encoding='utf-8').read())\n"
                  "open('outputs/v2.txt','w',encoding='utf-8').write(str(v*2))\n"),
        ),
    ])
    gid = g.submit(plan)
    st = _drive(g, gid)
    assert st["state"] == "succeeded" and st["progress"] == "2/2"
    jid = json.loads((tmp_path / "compute" / "graphs" / gid / "state.json").read_text("utf-8"))[
        "steps"]["double"]["job_id"]
    out = tmp_path / "compute" / "jobs" / jid / "outputs" / "v2.txt"
    assert out.read_text(encoding="utf-8") == "42"


# ── 多分支：并行 + 条件跳过 ──


def test_parallel_branches_both_run(tmp_path):
    g = ComputeGraph(str(tmp_path))
    plan = ComputePlan(steps=[
        ComputeStep(id="root", code="open('outputs/r.txt','w',encoding='utf-8').write('1')\n"),
        ComputeStep(id="left", needs=["root"],
                    code="open('outputs/l.txt','w',encoding='utf-8').write('L')\n"),
        ComputeStep(id="right", needs=["root"],
                    code="open('outputs/r2.txt','w',encoding='utf-8').write('R')\n"),
        ComputeStep(id="join", needs=["left", "right"],
                    code="open('outputs/j.txt','w',encoding='utf-8').write('J')\n"),
    ])
    st = _drive(g, g.submit(plan))
    assert st["state"] == "succeeded"
    assert all(st["steps"][s]["state"] == "succeeded" for s in ("left", "right", "join"))


def test_conditional_branch_skips_and_cascades(tmp_path):
    """when 不成立 → 本步 skipped，其下游整条也 skipped（不是 failed）。"""
    g = ComputeGraph(str(tmp_path))
    plan = ComputePlan(steps=[
        ComputeStep(id="probe", code=WRITE_OK.format(ok="False")),
        ComputeStep(id="heavy", needs=["probe"],
                    when=Predicate(step="probe", file="flag.json", key="ok", equals=True),
                    code="open('outputs/h.txt','w',encoding='utf-8').write('H')\n"),
        ComputeStep(id="after_heavy", needs=["heavy"],
                    code="open('outputs/x.txt','w',encoding='utf-8').write('X')\n"),
    ])
    st = _drive(g, g.submit(plan))
    assert st["steps"]["probe"]["state"] == "succeeded"
    assert st["steps"]["heavy"]["state"] == "skipped"
    assert st["steps"]["after_heavy"]["state"] == "skipped"   # 级联，不是失败
    assert st["state"] == "succeeded"                          # 跳过不算图失败


def test_conditional_branch_runs_when_true(tmp_path):
    g = ComputeGraph(str(tmp_path))
    plan = ComputePlan(steps=[
        ComputeStep(id="probe", code=WRITE_OK.format(ok="True")),
        ComputeStep(id="heavy", needs=["probe"],
                    when=Predicate(step="probe", file="flag.json", key="ok", equals=True),
                    code="open('outputs/h.txt','w',encoding='utf-8').write('H')\n"),
    ])
    st = _drive(g, g.submit(plan))
    assert st["steps"]["heavy"]["state"] == "succeeded"


# ── 循环：迭代到收敛 / 撞上限 ──

_ITER_CODE = (
    "import json, os\n"
    "prev = 0\n"
    "p = 'inputs/_prev/state.json'\n"
    "if os.path.exists(p):\n"
    "    prev = json.load(open(p, encoding='utf-8'))['n']\n"
    "n = prev + 1\n"
    "json.dump({'n': n}, open('outputs/state.json','w',encoding='utf-8'))\n"
)


def test_loop_iterates_until_predicate(tmp_path):
    """每轮把 n+1，until n>=3 → 恰好跑 3 轮（上一轮产物经 inputs/_prev 投放进来）。"""
    g = ComputeGraph(str(tmp_path))
    plan = ComputePlan(steps=[ComputeStep(
        id="iterate", code=_ITER_CODE,
        repeat=Repeat(until=Predicate(step="iterate", file="state.json", key="n", gte=3),
                      max_iters=10),
    )])
    st = _drive(g, g.submit(plan))
    assert st["state"] == "succeeded"
    assert st["steps"]["iterate"]["iter"] == 2      # 第 0,1,2 轮 → n=3
    assert not st["steps"]["iterate"].get("error")


def test_loop_stops_at_max_iters_and_reports(tmp_path):
    g = ComputeGraph(str(tmp_path))
    plan = ComputePlan(steps=[ComputeStep(
        id="iterate", code=_ITER_CODE,
        repeat=Repeat(until=Predicate(step="iterate", file="state.json", key="n", gte=99),
                      max_iters=2),
    )])
    st = _drive(g, g.submit(plan))
    assert st["steps"]["iterate"]["state"] == "succeeded"
    assert "上限" in st["steps"]["iterate"]["error"]   # 诚实记录：撞上限而非收敛


# ── 失败传播 ──


def test_failed_step_blocks_downstream(tmp_path):
    g = ComputeGraph(str(tmp_path))
    plan = ComputePlan(steps=[
        ComputeStep(id="bad", code="raise RuntimeError('nope')\n"),
        ComputeStep(id="after", needs=["bad"], code="print(1)\n"),
    ])
    st = _drive(g, g.submit(plan))
    assert st["steps"]["bad"]["state"] == "failed"
    assert st["steps"]["after"]["state"] == "blocked"
    assert st["state"] == "failed"


# ── 检查点：跨进程（引擎重启）恢复 ──


def test_checkpoint_resumes_with_fresh_instance(tmp_path):
    g1 = ComputeGraph(str(tmp_path))
    plan = ComputePlan(steps=[
        ComputeStep(id="slow", code="import time; time.sleep(0.8)\n"
                                    "open('outputs/a.txt','w',encoding='utf-8').write('a')\n"),
        ComputeStep(id="next", needs=["slow"],
                    code="open('outputs/b.txt','w',encoding='utf-8').write('b')\n"),
    ])
    gid = g1.submit(plan)
    assert g1.status(gid)["state"] == "running"

    g2 = ComputeGraph(str(tmp_path))     # 全新实例＝引擎重启，零内存状态
    st = _drive(g2, gid)
    assert st["state"] == "succeeded" and st["progress"] == "2/2"


# ── 指纹驱动的增量重跑 ──


def test_reuse_skips_unchanged_steps(tmp_path):
    g = ComputeGraph(str(tmp_path))
    plan = ComputePlan(steps=[
        ComputeStep(id="a", code="open('outputs/a.txt','w',encoding='utf-8').write('A')\n"),
        ComputeStep(id="b", needs=["a"],
                    code="open('outputs/b.txt','w',encoding='utf-8').write('B')\n"),
    ])
    def _steps(gid):  # noqa: ANN001, ANN202
        return json.loads(
            (tmp_path / "compute" / "graphs" / gid / "state.json").read_text("utf-8")
        )["steps"]

    gid1 = g.submit(plan)
    _drive(g, gid1)
    job_a, job_b = _steps(gid1)["a"]["job_id"], _steps(gid1)["b"]["job_id"]

    # 只改 b 的代码 → a 的指纹未变，应被复用（不重跑），b 重跑
    plan2 = ComputePlan(steps=[
        plan.steps[0],
        ComputeStep(id="b", needs=["a"],
                    code="open('outputs/b.txt','w',encoding='utf-8').write('B2')\n"),
    ])
    gid2 = g.submit(plan2, reuse_from=gid1)
    st2 = _drive(g, gid2)
    assert st2["state"] == "succeeded"
    s2 = _steps(gid2)
    assert s2["a"]["job_id"] == job_a                    # a 复用旧作业，没重算
    assert s2["a"].get("skipped_recompute") is True
    assert s2["b"]["job_id"] and s2["b"]["job_id"] != job_b    # b 确实重跑了（新作业）
    assert not s2["b"].get("skipped_recompute")
    # 且 b 的新产物是新代码的结果
    out_b = tmp_path / "compute" / "jobs" / s2["b"]["job_id"] / "outputs" / "b.txt"
    assert out_b.read_text(encoding="utf-8") == "B2"


# ── 取消 ──


def test_cancel_graph_kills_running_and_marks_pending(tmp_path):
    g = ComputeGraph(str(tmp_path))
    plan = ComputePlan(steps=[
        ComputeStep(id="slow", code="import time; time.sleep(30)\n"),
        ComputeStep(id="after", needs=["slow"], code="print(1)\n"),
    ])
    gid = g.submit(plan)
    assert g.status(gid)["state"] == "running"
    st = g.cancel(gid)
    assert st["state"] == "cancelled"
    assert st["steps"]["slow"]["state"] == "cancelled"
    assert st["steps"]["after"]["state"] == "cancelled"
    assert g.status(gid)["state"] == "cancelled"   # 终态稳定
