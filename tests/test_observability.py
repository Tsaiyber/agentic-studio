"""观测/成本闭环：catalog.estimate_cost + TrajectoryRecorder 记录回合 usage/成本。"""

import json

from agentic_studio.infra.providers import catalog
from agentic_studio.infra.session import SessionEvent
from agentic_studio.infra.trajectory import TrajectoryRecorder


def test_estimate_cost():
    # deepseek-v4-flash：in 0.14 / out 0.28 $/Mtok（cache-miss 输入价）
    assert catalog.estimate_cost("deepseek:deepseek-v4-flash", 1_000_000, 1_000_000) == 0.42
    # anthropic opus 4.8：in 5 / out 25
    assert catalog.estimate_cost("anthropic:claude-opus-4-8", 2_000_000, 0) == 10.0
    assert catalog.estimate_cost("anthropic:claude-opus-4-8", 0, 1_000_000) == 25.0
    # 未知模型 → None（不炸）
    assert catalog.estimate_cost("nope:x", 1, 1) is None


def test_trajectory_records_turn_usage(tmp_path):
    rec = TrajectoryRecorder(str(tmp_path / "trajectory.jsonl"))
    rec.record_user("你好")
    rec.consume(SessionEvent(type="turn_start"))
    rec.consume(SessionEvent(type="text_delta", text="回答"))
    usage = {"model": "deepseek:deepseek-v4-flash", "input": 100, "output": 50, "cost": 0.000082}
    rec.consume(SessionEvent(type="usage", data=usage))
    rec.consume(SessionEvent(type="agent_end"))

    steps = [json.loads(x) for x in
             (tmp_path / "trajectory.jsonl").read_text(encoding="utf-8").strip().splitlines()]
    assert steps[0]["role"] == "user"
    asst = steps[1]
    assert asst["role"] == "assistant" and asst["text"] == "回答"
    assert asst["usage"] == usage  # 用量/成本记进该回合 step（可供 E2 度量消费）


def test_usage_event_before_turn_start_ignored(tmp_path):
    # usage 只在 assistant step 打开时记录（无当前 step → 忽略，不炸）
    rec = TrajectoryRecorder(str(tmp_path / "t.jsonl"))
    rec.consume(SessionEvent(type="usage", data={"input": 1}))  # 无 turn_start
    rec.consume(SessionEvent(type="turn_start"))
    rec.consume(SessionEvent(type="agent_end"))
    steps = [json.loads(x) for x in
             (tmp_path / "t.jsonl").read_text(encoding="utf-8").strip().splitlines()]
    assert steps[0]["usage"] is None
