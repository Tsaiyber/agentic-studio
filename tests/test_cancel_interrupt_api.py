"""/cancel 与 /interrupt 端点 + cancelled 事件的 AG-UI 映射 —— hermetic 测，无 LLM。

要点：
- 停止/插话作用于**已打开**的会话（peek，不 open）——否则会白建一个引擎、还停不到正在跑的那个。
- cancelled 是干净收尾（RUN_FINISHED），不是 RUN_ERROR。
"""

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
pytest.importorskip("ag_ui")

from agentic_studio.infra.session import SessionEvent  # noqa: E402


class _RecordingEngine:
    def __init__(self) -> None:
        self.cancelled = False
        self.posted: list[tuple[str, bool, str]] = []

    def cancel(self) -> None:
        self.cancelled = True

    def post_message(self, text: str, *, urgent: bool = False, source: str = "") -> None:
        self.posted.append((text, urgent, source))


class _Holder:
    def __init__(self) -> None:
        self.engine = _RecordingEngine()


def _app(tmp_path):  # noqa: ANN001, ANN202
    from agentic_studio.server.app import create_app

    return create_app(base_dir=str(tmp_path), skills_root=str(tmp_path), default_model="fake:model")


def _client(app):  # noqa: ANN001, ANN202
    from fastapi.testclient import TestClient

    return TestClient(app)


# ── /cancel ──


def test_cancel_unopened_session_is_noop(tmp_path):
    app = _app(tmp_path)
    r = _client(app).post("/sessions/nope/cancel")
    assert r.status_code == 200
    assert r.json() == {"ok": False, "reason": "session not open"}


def test_cancel_open_session_sets_engine_cancel(tmp_path):
    app = _app(tmp_path)
    holder = _Holder()
    app.state.manager.peek = lambda sid: holder  # 已打开
    r = _client(app).post("/sessions/s1/cancel")
    assert r.json() == {"ok": True}
    assert holder.engine.cancelled is True


def test_cancel_never_builds_an_engine(tmp_path):
    """停止不该走 open()（那会装配一个新引擎）。"""
    app = _app(tmp_path)
    opened: list = []
    app.state.manager.open = lambda *a, **k: opened.append(1)
    _client(app).post("/sessions/s1/cancel")
    assert opened == []


# ── /interrupt ──


def test_interrupt_posts_to_inbox(tmp_path):
    app = _app(tmp_path)
    holder = _Holder()
    app.state.manager.peek = lambda sid: holder
    r = _client(app).post("/sessions/s1/interrupt", json={"text": "  换个方向  "})
    assert r.json() == {"ok": True}
    assert holder.engine.posted == [("换个方向", False, "user")]  # 已 strip、标 source


def test_interrupt_empty_text_rejected(tmp_path):
    app = _app(tmp_path)
    holder = _Holder()
    app.state.manager.peek = lambda sid: holder
    r = _client(app).post("/sessions/s1/interrupt", json={"text": "   "})
    assert r.json()["ok"] is False
    assert holder.engine.posted == []


def test_interrupt_unopened_session_is_noop(tmp_path):
    app = _app(tmp_path)
    r = _client(app).post("/sessions/nope/interrupt", json={"text": "hi"})
    assert r.json() == {"ok": False, "reason": "session not open"}


# ── cancelled → RUN_FINISHED（不是 RUN_ERROR）──


class _CancelledEngine:
    async def aprompt(self, text: str):  # noqa: ANN001, ANN202
        yield SessionEvent(type="text_delta", text="部分输出")
        yield SessionEvent(type="cancelled", text="用户已停止本回合")


class _CancelHolder:
    def __init__(self) -> None:
        self.engine = _CancelledEngine()
        self.capabilities = ["metric-query"]
        self.model = "m"


def test_agui_cancelled_finishes_cleanly(tmp_path):
    app = _app(tmp_path)
    app.state.manager.open = lambda *a, **k: _CancelHolder()
    body = {
        "thread_id": "s1", "run_id": "r1",
        "messages": [{"id": "u1", "role": "user", "content": "做X"}],
        "tools": [], "context": [], "state": {}, "forwarded_props": {},
    }
    r = _client(app).post("/agui", json=body, headers={"Accept": "text/event-stream"})
    assert r.status_code == 200
    text = r.text
    assert "部分输出" in text          # 取消前已产出的内容保留
    assert "RUN_FINISHED" in text      # 干净收尾
    assert "RUN_ERROR" not in text     # 取消不是故障


# ── 判断队列裁决 → 旁路补记进轨迹（人的高杠杆监督信号，E1/E3）──


def test_judgment_resolution_lands_in_trajectory(tmp_path):
    import json as _json
    from pathlib import Path

    sid = "s1"
    ws = Path(tmp_path) / f"write-{sid}"
    ws.mkdir(parents=True)
    (ws / "judgment_queue.json").write_text(
        _json.dumps({"items": [{
            "id": "gap-s1-42", "type": "gap", "ref": "s1",
            "detail": "覆盖缺口", "suggested_action": "gather",
            "leverage": 3, "status": "open", "meta": {},
        }]}, ensure_ascii=False),
        encoding="utf-8",
    )

    app = _app(tmp_path)
    r = _client(app).post(
        f"/sessions/{sid}/judgments/gap-s1-42",
        json={"status": "resolved", "note": "已补证据"},
    )
    assert r.json() == {"id": "gap-s1-42", "status": "resolved"}

    steps = [
        _json.loads(ln)
        for ln in (ws / "trajectory.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert len(steps) == 1
    assert steps[0]["role"] == "judgment"
    assert steps[0]["judgment"] == {
        "item_id": "gap-s1-42", "status": "resolved", "note": "已补证据",
    }
