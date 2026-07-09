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
    assert len(a["tools"]) == 1
    assert a["tools"][0]["name"] == "gw_generate" and a["tools"][0]["is_error"] is False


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
    assert a["tools"][0]["name"] == "run_sql" and a["tools"][0]["is_error"] is True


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


# ── P1：补全监督信号（args / result / 裁决）——E3 证伪与"从轨迹学 triage"的输入 ──


def test_tool_args_and_result_captured(tmp_path):
    p = tmp_path / "t.jsonl"
    rec = TrajectoryRecorder(str(p))
    for ev in [
        SessionEvent(type="turn_start"),
        SessionEvent(type="tool_start", tool_name="ls", tool_call_id="c1"),
        SessionEvent(
            type="tool_end", tool_name="ls", tool_call_id="c1",
            text="a.md\nb.md", data={"args": {"path": "/loaded/doc"}},
        ),
        SessionEvent(type="agent_end"),
    ]:
        rec.consume(ev)
    tc = _read(p)[0]["tools"][0]
    assert tc["args"] == {"path": "/loaded/doc"}
    assert tc["result"] == "a.md\nb.md"
    assert tc["call_id"] == "c1"


def test_secrets_redacted_in_args(tmp_path):
    """DSN / 口令 / 密钥不落轨迹（隐私闸）。"""
    p = tmp_path / "t.jsonl"
    rec = TrajectoryRecorder(str(p))
    for ev in [
        SessionEvent(type="turn_start"),
        SessionEvent(type="tool_start", tool_name="run_sql", tool_call_id="c1"),
        SessionEvent(
            type="tool_end", tool_name="run_sql", tool_call_id="c1",
            data={"args": {
                "dsn": "postgres://u:hunter2@h/db",
                "api_key": "sk-abc",
                "url": "postgres://u:hunter2@h/db",   # 裸 DSN 出现在非敏感 key 里也要洗
                "sql": "select 1",
            }},
        ),
        SessionEvent(type="agent_end"),
    ]:
        rec.consume(ev)
    args = _read(p)[0]["tools"][0]["args"]
    assert args["dsn"] == "***" and args["api_key"] == "***"
    assert "hunter2" not in args["url"] and "***" in args["url"]
    assert args["sql"] == "select 1"          # 非敏感值原样保留


def test_long_result_truncated(tmp_path):
    p = tmp_path / "t.jsonl"
    rec = TrajectoryRecorder(str(p))
    for ev in [
        SessionEvent(type="turn_start"),
        SessionEvent(type="tool_start", tool_name="read_file", tool_call_id="c1"),
        SessionEvent(type="tool_end", tool_name="read_file", tool_call_id="c1", text="x" * 5000),
        SessionEvent(type="agent_end"),
    ]:
        rec.consume(ev)
    res = _read(p)[0]["tools"][0]["result"]
    assert len(res) < 1200 and "截断" in res       # 全文在 workspace，轨迹只留预览


def test_same_tool_called_twice_pairs_by_call_id(tmp_path):
    """回归：此前按 tool_name 做键，同名工具重复调用会互相覆盖，is_error/结果挂错。"""
    p = tmp_path / "t.jsonl"
    rec = TrajectoryRecorder(str(p))
    for ev in [
        SessionEvent(type="turn_start"),
        SessionEvent(type="tool_start", tool_name="ls", tool_call_id="a"),
        SessionEvent(type="tool_start", tool_name="ls", tool_call_id="b"),
        SessionEvent(type="tool_end", tool_name="ls", tool_call_id="a", text="ok"),
        SessionEvent(type="tool_end", tool_name="ls", tool_call_id="b", is_error=True, text="boom"),
        SessionEvent(type="agent_end"),
    ]:
        rec.consume(ev)
    a, b = _read(p)[0]["tools"]
    assert a["call_id"] == "a" and a["is_error"] is False and a["result"] == "ok"
    assert b["call_id"] == "b" and b["is_error"] is True and b["result"] == "boom"


def test_judgment_resolution_recorded(tmp_path):
    p = tmp_path / "t.jsonl"
    rec = TrajectoryRecorder(str(p))
    rec.record_user("写")
    rec.record_judgment("j1", "resolved", "已核对来源")
    steps = _read(p)
    assert steps[1]["role"] == "judgment"
    assert steps[1]["judgment"] == {"item_id": "j1", "status": "resolved", "note": "已核对来源"}


def test_index_continues_across_recorders(tmp_path):
    """回归：续跑/旁路追加时 index 从 0 重来会与旧步骤撞车。"""
    p = tmp_path / "t.jsonl"
    TrajectoryRecorder(str(p)).record_user("第一次会话")
    TrajectoryRecorder(str(p)).record_judgment("j1", "dismissed")   # 另一个 recorder 追加
    steps = _read(p)
    assert [s["index"] for s in steps] == [0, 1]
