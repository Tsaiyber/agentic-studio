"""学习闭环：消费 E1 轨迹产度量（eval/metrics：trajectory_digest + usage 汇总）。"""

import json

from agentic_studio.eval.metrics import (
    digest_from_workspace,
    trajectory_digest,
    usage_from_trajectory,
)


def _steps() -> list[dict]:
    return [
        {"index": 0, "role": "user", "text": "做X"},
        {"index": 1, "role": "assistant", "text": "好",
         "tools": [{"name": "run_sql", "is_error": False},
                   {"name": "run_sql", "is_error": True}],
         "usage": {"model": "deepseek:deepseek-v4-flash", "input": 200, "output": 80,
                   "cost": 0.0001}},
        {"index": 2, "role": "assistant", "text": "完成",
         "tools": [{"name": "read_file", "is_error": False}],
         "usage": {"input": 100, "output": 40, "cost": 0.00005}},
        {"index": 3, "role": "assistant", "error": "BoomError"},
    ]


def test_usage_from_trajectory():
    ti, to, cost = usage_from_trajectory(_steps())
    assert ti == 300 and to == 120
    assert cost == round(0.0001 + 0.00005, 6)


def test_trajectory_digest():
    d = trajectory_digest(_steps())
    assert d.turns == 3                        # 3 个 assistant step
    assert d.tool_calls == 3 and d.tool_errors == 1
    assert d.error_rate == round(1 / 3, 3)
    assert d.tool_freq == {"run_sql": 2, "read_file": 1}   # 降序
    assert d.input_tokens == 300 and d.output_tokens == 120
    assert d.cost == round(0.00015, 6)
    assert d.errors == ["BoomError"]


def test_digest_from_workspace(tmp_path):
    (tmp_path / "trajectory.jsonl").write_text(
        "\n".join(json.dumps(s, ensure_ascii=False) for s in _steps()), encoding="utf-8")
    d = digest_from_workspace(str(tmp_path))
    assert d.turns == 3 and d.cost == round(0.00015, 6)
    assert digest_from_workspace(str(tmp_path / "empty")).steps == 0   # 无轨迹 → 空
