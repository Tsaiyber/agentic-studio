"""E3 证伪实验度量层（agentic_studio/eval）—— 确定性单测，合成产物，无 LLM。"""

import json

from agentic_studio.eval import (
    Condition,
    RunMetrics,
    falsification_verdict,
    metrics_from_artifacts,
    metrics_from_workspace,
    render_comparison,
    weakly_dominates,
)
from agentic_studio.eval.metrics import burden_from_artifacts, quality_from_artifacts

_SECTIONS = [
    {"id": "1.1", "status": "ok", "text": "面积 7840.75 万亩[FARMLAND_AREA]。"},
    {"id": "1.2", "status": "ok", "text": "水田下降[PADDY_FIELD_AREA]。"},
    {"id": "2.1", "status": "gap", "text": "（数据缺口：需人口数据。）"},
]
_JUDGMENTS = [
    {"id": "contradiction-4.1-1", "type": "contradiction", "leverage": 5, "status": "open"},
    {"id": "gap-2.1-2", "type": "gap", "leverage": 3, "status": "open"},
    {"id": "u3", "type": "ungrounded_number", "leverage": 5, "status": "resolved"},
]


def test_quality_from_artifacts():
    q = quality_from_artifacts(_SECTIONS, _JUDGMENTS)
    assert q.sections_total == 3 and q.sections_ok == 2 and q.sections_gap == 1
    assert q.completion_ratio == 2 / 3
    assert q.contradictions == 1 and q.gaps == 1 and q.ungrounded_numbers == 1
    assert q.cite_markers == 2  # [FARMLAND_AREA] + [PADDY_FIELD_AREA]
    assert q.chars > 0


def test_burden_from_artifacts():
    b = burden_from_artifacts(_JUDGMENTS)
    assert b.judgment_items == 3
    assert b.judgment_open == 2                  # 一个 resolved 不计 open
    assert b.high_leverage_open == 1             # 仅 open 的 L5；resolved 的 L5 不计
    assert b.by_leverage == {5: 2, 3: 1}


def test_metrics_from_artifacts_with_trajectory():
    bs = {"label": "四川", "run": {"model": "deepseek:deepseek-v4-flash"}, "sections": _SECTIONS}
    traj = [
        {"role": "user", "text": "写"},
        {"role": "assistant", "text": "好", "tools": [
            {"name": "gw_generate", "is_error": False},
            {"name": "run_sql", "is_error": True},
        ]},
    ]
    m = metrics_from_artifacts(bs, _JUDGMENTS, traj)
    assert m.label == "四川" and m.model == "deepseek:deepseek-v4-flash"
    assert m.faithfulness_failures == 2          # contradiction(1) + ungrounded(1) + dangling(0)
    assert m.burden.turns == 1 and m.burden.tool_calls == 2 and m.burden.tool_errors == 1


def test_metrics_from_workspace_roundtrip(tmp_path):
    (tmp_path / "brief_state.json").write_text(
        json.dumps({"label": "ws", "run": {"model": "m"}, "sections": _SECTIONS}),
        encoding="utf-8",
    )
    (tmp_path / "judgment_queue.json").write_text(
        json.dumps({"items": _JUDGMENTS}), encoding="utf-8"
    )
    m = metrics_from_workspace(str(tmp_path))
    assert m.label == "ws" and m.quality.sections_ok == 2 and m.burden.judgment_open == 2


def test_metrics_from_workspace_missing_is_empty(tmp_path):
    m = metrics_from_workspace(str(tmp_path))     # 空目录
    assert m.quality.sections_total == 0 and m.burden.judgment_items == 0


def _run(label, completion, faith_fails, high_open):
    m = RunMetrics(label=label)
    m.quality.sections_total = 10
    m.quality.sections_ok = int(completion * 10)
    m.quality.completion_ratio = completion
    m.quality.contradictions = faith_fails       # 计入 faithfulness_failures
    m.burden.high_leverage_open = high_open
    return m


def test_weakly_dominates():
    full = _run("full", 1.0, 0, 0)
    worse = _run("worse", 0.8, 2, 3)
    equal = _run("equal", 1.0, 0, 0)
    assert weakly_dominates(equal, full) is True     # 不劣不高 → 弱占优
    assert weakly_dominates(worse, full) is False


def test_falsification_verdict_no_counterevidence():
    full = _run("full", 1.0, 0, 0)
    worse = _run("ablate", 0.7, 3, 5)
    verdict = falsification_verdict([full, worse], "full")
    assert "未见反证" in verdict


def test_falsification_verdict_counterevidence():
    full = _run("full", 0.8, 2, 4)
    better = _run("ablate", 0.9, 1, 2)               # 严格更优（某轴更好、无一轴更差）
    verdict = falsification_verdict([full, better], "full")
    assert "反证信号" in verdict and "ablate" in verdict


def test_falsification_verdict_tie_is_inconclusive():
    # 三轴全等（如护栏未触发：双方 0 失败）→ 无可测差异，inconclusive，非反证
    full = _run("full", 1.0, 0, 0)
    tie = _run("ablate", 1.0, 0, 0)
    verdict = falsification_verdict([full, tie], "full")
    assert "inconclusive" in verdict and "反证信号" not in verdict


def test_render_comparison_and_condition():
    runs = [_run("full", 1.0, 0, 0), _run("ablate", 0.8, 1, 2)]
    table = render_comparison(runs)
    assert "full" in table and "ablate" in table and "完成率" in table
    assert Condition(name="full").is_full is True
    assert Condition(name="no-guard", guardrail=False).is_full is False
