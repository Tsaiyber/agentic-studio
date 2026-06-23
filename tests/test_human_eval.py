"""人评金标准测量结构（eval/human_eval.py）—— 确定性单测，fake 读数，无人无 LLM。"""

import pytest

from agentic_studio.eval.human_eval import HumanEvalRecord, aggregate_human, compare_human


def test_per_judgment_operationalizes_the_bet():
    r = HumanEvalRecord(condition="draft-first", deliverability=4, judgment_count=8, minutes=20)
    assert r.per_judgment == 0.5            # 4/8
    assert r.per_minute == pytest.approx(0.2)


def test_compare_direction_draft_better():
    draft = HumanEvalRecord(condition="draft-first", deliverability=4, judgment_count=5, minutes=15)
    plan = HumanEvalRecord(condition="plan-first", deliverability=4, judgment_count=10, minutes=25)
    out = compare_human(draft, plan)
    assert "draft-first 方向占优" in out
    assert "不构成结论" in out               # 单样本诚实边界

def test_compare_tie_when_close():
    a = HumanEvalRecord(condition="draft-first", deliverability=4, judgment_count=8, minutes=20)
    b = HumanEvalRecord(condition="plan-first", deliverability=4, judgment_count=8, minutes=20)
    assert "无明显方向" in compare_human(a, b)


def test_aggregate_flags_small_sample():
    recs = [
        HumanEvalRecord(condition="draft-first", deliverability=4, judgment_count=5, minutes=10),
        HumanEvalRecord(condition="plan-first", deliverability=3, judgment_count=9, minutes=18),
    ]
    agg = aggregate_human(recs)
    assert agg["conclusive"] is False        # 每条件 n=1 < 8
    assert "样本不足" in agg["note"]
    assert agg["by_condition"]["draft-first"]["mean_per_judgment"] == pytest.approx(0.8)


def test_deliverability_bounds_enforced():
    with pytest.raises(ValueError):
        HumanEvalRecord(condition="x", deliverability=6, judgment_count=1, minutes=1)
