"""server /swarm 端点（C2）—— 端点接线 hermetic 测：fake SwarmRuntime，无 LLM、无真 swarm。"""

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from agentic_studio.infra.session import SessionEvent  # noqa: E402


class _FakeInbox:
    def pending(self) -> bool:
        return False


class _FakeCoord:
    def __init__(self) -> None:
        self.inbox = _FakeInbox()

    def prompt(self, task: str):
        yield SessionEvent(type="text_delta", text=f"汇总:{task}")

    async def aprompt(self, task: str):
        yield SessionEvent(type="text_delta", text=f"流式:{task}")


class _FakeRT:
    """替身 SwarmRuntime：验证 /swarm 端点的接线（创建→open_root→驱动→snapshot→close）。"""

    def __init__(self, **kw) -> None:
        self.kw = kw
        self._sid = None

    def open_root(self, sid: str):
        self._sid = sid
        return _FakeCoord()

    def join(self, timeout=None) -> None:
        pass

    def snapshot(self) -> dict:
        return {"agents": [{"session_id": self._sid, "depth": 0, "lifecycle": "completed"}],
                "plans": {}}

    def close(self) -> None:
        pass


def test_run_swarm_endpoint(tmp_path, monkeypatch):
    import agentic_studio.infra.swarm as swarm_mod
    monkeypatch.setattr(swarm_mod, "SwarmRuntime", _FakeRT)

    from fastapi.testclient import TestClient

    from agentic_studio.server.app import create_app

    app = create_app(base_dir=str(tmp_path), skills_root=str(tmp_path), default_model="fake:model")
    client = TestClient(app)
    r = client.post(
        "/swarm",
        json={"session_id": "sw1", "task": "做X", "capabilities": ["metric-query"]},
    )
    assert r.status_code == 200
    data = r.json()
    assert data["session_id"] == "sw1"
    assert "汇总:做X" in data["report"]          # coordinator 输出被收集
    assert data["agents"][0]["session_id"] == "sw1"  # snapshot 成员回传


def test_run_swarm_rejects_bad_sid(tmp_path, monkeypatch):
    import agentic_studio.infra.swarm as swarm_mod
    monkeypatch.setattr(swarm_mod, "SwarmRuntime", _FakeRT)
    from fastapi.testclient import TestClient

    from agentic_studio.server.app import create_app

    app = create_app(base_dir=str(tmp_path), skills_root=str(tmp_path), default_model="fake:model")
    client = TestClient(app)
    r = client.post("/swarm", json={"session_id": "bad id!", "task": "x",
                                    "capabilities": ["metric-query"]})
    assert r.status_code == 400  # _safe_sid 拒非法 id


def test_swarm_stream_ws_streams_then_done(tmp_path, monkeypatch):
    import agentic_studio.infra.swarm as swarm_mod
    monkeypatch.setattr(swarm_mod, "SwarmRuntime", _FakeRT)
    from fastapi.testclient import TestClient

    from agentic_studio.server.app import create_app

    app = create_app(base_dir=str(tmp_path), skills_root=str(tmp_path), default_model="fake:model")
    client = TestClient(app)
    with client.websocket_connect("/swarm/stream") as wsc:
        wsc.send_json({"session_id": "sw1", "task": "做X", "capabilities": ["metric-query"]})
        ev1 = wsc.receive_json()
        assert ev1["type"] == "text_delta" and "流式:做X" in ev1["text"]   # coordinator 实时事件
        ev2 = wsc.receive_json()
        assert ev2["type"] == "swarm_done"                                 # 末帧成员/plan
        assert ev2["data"]["agents"][0]["session_id"] == "sw1"
