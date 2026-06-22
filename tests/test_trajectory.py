"""轨迹记录器（infra/trajectory.py）—— 确定性单测，喂假 SessionEvent。"""

import json

from agentic_studio.infra.session import SessionEvent
from agentic_studio.infra.trajectory import TrajectoryRecorder


def _read(path):
    return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines()]


def test_records_user_and_assistant_turn(tmp_path):
    p = tmp_path / "trajectory.jsonl"
    rec = TrajectoryRecorder(str(p))
    rec.record_user("写一份简报")
    for ev in [
        SessionEvent(type="turn_start"),
        SessionEvent(type="text_delta", text="好的，"),
        SessionEvent(type="text_delta", text="开始。"),
        SessionEvent(type="tool_start", tool_name="gw_generate"),
        SessionEvent(type="tool_end", tool_name="gw_generate", is_error=False),
        SessionEvent(type="agent_end"),
    ]:
        rec.consume(ev)

    steps = _read(p)
    assert len(steps) == 2
    assert steps[0]["role"] == "user" and steps[0]["text"] == "写一份简报"
    assert steps[0]["index"] == 0
    a = steps[1]
    assert a["role"] == "assistant" and a["index"] == 1
    assert a["text"] == "好的，开始。"
    assert a["tools"] == [{"name": "gw_generate", "is_error": False}]


def test_tool_error_marked(tmp_path):
    p = tmp_path / "t.jsonl"
    rec = TrajectoryRecorder(str(p))
    for ev in [
        SessionEvent(type="turn_start"),
        SessionEvent(type="tool_start", tool_name="run_sql"),
        SessionEvent(type="tool_end", tool_name="run_sql", is_error=True),
        SessionEvent(type="agent_end"),
    ]:
        rec.consume(ev)
    a = _read(p)[0]
    assert a["tools"][0] == {"name": "run_sql", "is_error": True}


def test_permission_captured(tmp_path):
    p = tmp_path / "t.jsonl"
    rec = TrajectoryRecorder(str(p))
    for ev in [
        SessionEvent(type="turn_start"),
        SessionEvent(
            type="permission_request", tool_name="gw_generate",
            data={"id": "x", "tool_name": "gw_generate", "args": {}},
        ),
        SessionEvent(type="agent_end"),
    ]:
        rec.consume(ev)
    a = _read(p)[0]
    assert a["permission"]["tool_name"] == "gw_generate"


def test_error_flushes_step(tmp_path):
    p = tmp_path / "t.jsonl"
    rec = TrajectoryRecorder(str(p))
    rec.consume(SessionEvent(type="turn_start"))
    rec.consume(SessionEvent(type="error", text="RuntimeError: boom"))
    rec.end_turn()  # 引擎在 error 后手动 end_turn（prompt 的 except 分支）
    a = _read(p)[0]
    assert a["error"] == "RuntimeError: boom" and a["role"] == "assistant"
