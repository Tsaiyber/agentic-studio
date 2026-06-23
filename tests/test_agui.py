"""AG-UI /agui SSE 端点 —— hermetic 测：fake 引擎驱动 aprompt，断言 AG-UI 事件流，无 LLM。"""

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
pytest.importorskip("ag_ui")

from agentic_studio.infra.session import SessionEvent  # noqa: E402


class _FakeEngine:
    async def aprompt(self, text: str):
        yield SessionEvent(type="text_delta", text=f"hi:{text}")
        yield SessionEvent(type="tool_start", tool_name="db_series")
        yield SessionEvent(type="tool_end", tool_name="db_series")
        yield SessionEvent(type="agent_end")


class _FakeHolder:
    def __init__(self) -> None:
        self.engine = _FakeEngine()
        self.capabilities = ["metric-query"]
        self.model = "m"


def _app(tmp_path):
    from agentic_studio.server.app import create_app
    return create_app(base_dir=str(tmp_path), skills_root=str(tmp_path), default_model="fake:model")


def _body(thread_id: str, content: str) -> dict:
    msgs = [{"id": "u1", "role": "user", "content": content}] if content else []
    return {"thread_id": thread_id, "run_id": "r1", "messages": msgs,
            "tools": [], "context": [], "state": {}, "forwarded_props": {}}


def test_agui_streams_agui_events(tmp_path):
    from fastapi.testclient import TestClient
    app = _app(tmp_path)
    app.state.manager.open = lambda *a, **k: _FakeHolder()   # 不建真引擎
    client = TestClient(app)
    r = client.post("/agui", json=_body("s1", "做X"), headers={"Accept": "text/event-stream"})
    assert r.status_code == 200
    assert "text/event-stream" in r.headers.get("content-type", "")   # 头与体一致（曾误标 proto）
    body = r.text
    assert "RUN_STARTED" in body
    assert "TEXT_MESSAGE_CHUNK" in body and "hi:做X" in body   # text_delta → chunk
    assert "TOOL_CALL_START" in body and "db_series" in body   # tool_start → 工具调用
    assert "TOOL_CALL_END" in body
    assert "RUN_FINISHED" in body                              # agent_end → run finished


def test_skills_lists_units_by_kind(tmp_path):
    from fastapi.testclient import TestClient
    client = TestClient(_app(tmp_path))
    r = client.get("/skills")
    assert r.status_code == 200
    units = r.json()["units"]
    names = {u["name"] for u in units}
    assert "geoio" in names                                    # 内置能力在列
    assert any(u["kind"] == "capability" for u in units)
    assert all({"name", "kind", "description"} <= u.keys() for u in units)


def test_agui_rejects_bad_thread_id(tmp_path):
    from fastapi.testclient import TestClient
    client = TestClient(_app(tmp_path))
    r = client.post("/agui", json=_body("bad id!", "x"))
    assert r.status_code == 400   # _safe_sid 拒非法 thread_id
