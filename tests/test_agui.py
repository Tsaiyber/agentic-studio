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
        yield SessionEvent(
            type="tool_end", tool_name="db_series",
            text="[✓ 已画图] figures/chart-1.plotly.json",  # 工具结果 → TOOL_CALL_RESULT
            data={"args": {"figure": {"data": [{"type": "bar"}]}}},
        )
        # 回合用量/成本 → CustomEvent（状态栏）
        yield SessionEvent(type="usage", data={
            "model": "deepseek:deepseek-chat",
            "input": 100, "output": 50, "cost": 0.000123})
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
    assert "TOOL_CALL_ARGS" in body and "figure" in body        # tool_end.data.args → 供内联渲染
    assert "TOOL_CALL_END" in body
    # tool_end.text → TOOL_CALL_RESULT（前端渲染器 result，render_chart 据此取图路径）
    assert "TOOL_CALL_RESULT" in body and "chart-1.plotly.json" in body
    assert "usage" in body and "0.000123" in body             # usage → CUSTOM 事件（状态栏成本）
    assert "RUN_FINISHED" in body                              # agent_end → run finished


class _FakeEngineMulti:
    """并行多工具同回合（starts 都在 ends 前）：plot 先启动、run_python 后启动。
    旧实现用单一共享 id → plot 的 figure 会错挂到后启动的 run_python；本例正是复现点。"""

    async def aprompt(self, text: str):
        yield SessionEvent(type="tool_start", tool_name="plot", tool_call_id="P")
        yield SessionEvent(type="tool_start", tool_name="run_python", tool_call_id="R")
        yield SessionEvent(type="tool_end", tool_name="plot", tool_call_id="P",
                           data={"args": {"figure": {"data": [{"type": "scatter3d"}]}}})
        yield SessionEvent(type="tool_end", tool_name="run_python", tool_call_id="R",
                           data={"args": {"code": "print(1)"}})
        yield SessionEvent(type="agent_end")


def test_agui_multi_tool_args_mapped_to_correct_call(tmp_path):
    """回归：多工具时 plot 的 figure 必须挂到 plot 调用，而非错挂到先启动的 run_python。"""
    import json

    from fastapi.testclient import TestClient

    app = _app(tmp_path)

    class _H(_FakeHolder):
        def __init__(self) -> None:
            self.engine = _FakeEngineMulti()
            self.capabilities = []
            self.model = "m"

    app.state.manager.open = lambda *a, **k: _H()
    body = TestClient(app).post(
        "/agui", json=_body("s1", "画图"), headers={"Accept": "text/event-stream"}
    ).text
    events = []
    for line in body.splitlines():
        if line.startswith("data:"):
            try:
                events.append(json.loads(line[5:].strip()))
            except ValueError:
                pass

    def _id(e):
        return e.get("toolCallId") or e.get("tool_call_id")

    def _name(e):
        return e.get("toolCallName") or e.get("tool_call_name")

    plot_start = next(e for e in events
                      if e.get("type") == "TOOL_CALL_START" and _name(e) == "plot")
    fig_args = next(e for e in events
                    if e.get("type") == "TOOL_CALL_ARGS" and "scatter3d" in (e.get("delta") or ""))
    assert _id(fig_args) == _id(plot_start)   # figure 挂到 plot 的调用 id，不串到 run_python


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


def test_mask_dsn_hides_password():
    from agentic_studio.server.app import _mask_dsn
    out = _mask_dsn("postgresql://user:secret@host:5432/db")
    assert "secret" not in out and "***" in out and "user" in out and "host" in out


def test_resources_mount_unmount_wiring(tmp_path):
    """挂载/卸载端点接线：真 prepare_source + 真 _mask_dsn，假 reconfigure（不触发真 build）。"""
    from fastapi.testclient import TestClient
    app = _app(tmp_path)
    mgr = app.state.manager

    class _Spec:
        def __init__(self):
            self.mounts = {}
            self.db_specs = []
            self.corpus_dir = None

    holder = type("H", (), {"spec": _Spec()})()
    captured: dict = {}

    def fake_reconfigure(sid, **delta):
        captured.clear()
        captured.update(delta)
        for k, v in (delta.get("add_mounts") or {}).items():
            holder.spec.mounts[k] = v
        for alias, dsn in delta.get("add_db") or []:
            holder.spec.db_specs.append((alias, dsn))
        for p in delta.get("remove_mounts") or []:
            holder.spec.mounts.pop(p, None)
        return holder

    mgr.open = lambda sid, **k: holder       # list_resources 用
    mgr.reconfigure = fake_reconfigure
    client = TestClient(app)

    folder = tmp_path / "data"
    folder.mkdir()
    r = client.post("/sessions/s1/resources", json={"source": str(folder), "name": "mydata"})
    assert r.status_code == 200
    assert captured["add_mounts"] == {"/loaded/mydata": str(folder.resolve())}
    assert any(m["prefix"] == "/loaded/mydata" for m in r.json()["mounts"])

    r2 = client.post(
        "/sessions/s1/resources", json={"source": "postgresql://u:secret@h/db", "name": "cdb"})
    assert captured["add_db"] == [("cdb", "postgresql://u:secret@h/db")]
    db = r2.json()["db"]
    assert any(x["alias"] == "cdb" and "***" in x["dsn"] and "secret" not in x["dsn"] for x in db)

    r3 = client.delete("/sessions/s1/resources", params={"prefix": "/loaded/mydata"})
    assert r3.status_code == 200 and captured["remove_mounts"] == ["/loaded/mydata"]
    assert not any(m["prefix"] == "/loaded/mydata" for m in r3.json()["mounts"])


def test_config_get_and_patch(tmp_path):
    """能力/模型设置端点：GET 返回当前+可选；PATCH 透传 set_config（faked，不真 build）。"""
    from fastapi.testclient import TestClient
    app = _app(tmp_path)
    mgr = app.state.manager
    attrs = {"capabilities": ["grounded-writing"], "model": "deepseek:x", "mcp": []}
    holder = type("H", (), attrs)()
    mgr.open = lambda sid, **k: holder
    cap = {}

    def fake_set_config(sid, *, capabilities=None, model=None):
        cap["capabilities"] = capabilities
        cap["model"] = model
        if capabilities is not None:
            holder.capabilities = capabilities
        return holder

    mgr.set_config = fake_set_config
    client = TestClient(app)
    g = client.get("/sessions/s1/config").json()
    assert g["capabilities"] == ["grounded-writing"]
    assert "geoio" in g["available"]                       # 全部可选能力在列
    p = client.patch("/sessions/s1/config", json={"capabilities": ["grounded-writing", "geoio"]})
    assert p.status_code == 200 and cap["capabilities"] == ["grounded-writing", "geoio"]


def test_resolve_judgment_endpoint(tmp_path):
    """飞行员驾舱：判断项处置端点 —— 确定性写 judgment_queue.json（不触发 agent）。"""
    import json
    from pathlib import Path

    from fastapi.testclient import TestClient
    app = _app(tmp_path)
    ws = Path(app.state.manager.workspace_for("s1"))
    ws.mkdir(parents=True, exist_ok=True)
    (ws / "judgment_queue.json").write_text(
        json.dumps({"items": [
            {"id": "j1", "type": "gap", "ref": "1.2", "detail": "缺数据",
             "suggested_action": "补", "leverage": 3, "status": "open"},
        ]}, ensure_ascii=False),
        encoding="utf-8",
    )
    client = TestClient(app)
    r = client.post("/sessions/s1/judgments/j1", json={"status": "resolved", "note": "已补"})
    assert r.status_code == 200 and r.json()["status"] == "resolved"
    data = json.loads((ws / "judgment_queue.json").read_text(encoding="utf-8"))
    assert next(d for d in data["items"] if d["id"] == "j1")["status"] == "resolved"
    # 未知 id → 400（清晰报错，不静默）
    bad = client.post("/sessions/s1/judgments/nope", json={"status": "resolved"})
    assert bad.status_code == 400


def test_session_digest_endpoint(tmp_path):
    """会话观测摘要端点：消费 trajectory.jsonl → 回合/工具/成本（观测/学习闭环上 UI）。"""
    import json
    from pathlib import Path

    from fastapi.testclient import TestClient
    app = _app(tmp_path)
    ws = Path(app.state.manager.workspace_for("s1"))
    ws.mkdir(parents=True, exist_ok=True)
    steps = [
        {"index": 0, "role": "user", "text": "x"},
        {"index": 1, "role": "assistant",
         "tools": [{"name": "run_sql", "is_error": False}],
         "usage": {"input": 100, "output": 50, "cost": 0.0001}},
    ]
    (ws / "trajectory.jsonl").write_text(
        "\n".join(json.dumps(s) for s in steps), encoding="utf-8")
    client = TestClient(app)
    d = client.get("/sessions/s1/digest").json()
    assert d["turns"] == 1 and d["tool_calls"] == 1 and d["cost"] == round(0.0001, 6)
    assert d["input_tokens"] == 100 and d["tool_freq"] == {"run_sql": 1}
    # 无轨迹会话 → 空 digest（不炸）
    assert client.get("/sessions/nope/digest").json()["steps"] == 0


def test_approve_endpoint_wiring(tmp_path):
    """HITL /approve → 会话审闸 resolve（前端裁决解阻塞工具调用）。"""
    from fastapi.testclient import TestClient
    app = _app(tmp_path)
    calls = {}

    class _Gate:
        def resolve(self, req_id, ok):
            calls["req_id"] = req_id
            calls["ok"] = ok
            return True

    holder = type("H", (), {"engine": type("E", (), {"approval_gate": _Gate()})()})()
    app.state.manager.open = lambda sid, **k: holder
    client = TestClient(app)
    r = client.post("/sessions/s1/approve", json={"req_id": "appr-1", "decision": "allow"})
    assert r.json()["resolved"] is True
    assert calls == {"req_id": "appr-1", "ok": True}


def test_models_endpoint(tmp_path):
    """模型目录端点（快速切换下拉用）：id/tier/available。"""
    from fastapi.testclient import TestClient
    client = TestClient(_app(tmp_path))
    ms = client.get("/models").json()["models"]
    ids = {m["id"] for m in ms}
    assert "anthropic:claude-opus-4-8" in ids and "deepseek:deepseek-chat" in ids
    assert all("tier" in m and "available" in m for m in ms)


def test_session_skills_list_and_delete(tmp_path):
    """技能面板：列内置能力/工作流 + 会话自造 skill；删会话 skill（内置不受影响）。"""
    from pathlib import Path

    from fastapi.testclient import TestClient
    app = _app(tmp_path)
    # 会话自造 skill
    sdir = Path(app.state.manager.workspace_for("s1")) / "skills" / "周报流程"
    sdir.mkdir(parents=True)
    (sdir / "SKILL.md").write_text(
        "---\nname: 周报流程\ndescription: 按模板出周报\nkind: skill\n---\n步骤", encoding="utf-8")
    client = TestClient(app)
    d = client.get("/sessions/s1/skills").json()
    assert any(u["name"] == "grounded-writing" for u in d["builtin"])   # 内置工作流在列
    assert not any(u["name"] == "writing-microloop" for u in d["builtin"])  # building-block 不列
    assert d["session"] == [{"name": "周报流程", "description": "按模板出周报"}]
    # 删会话 skill
    assert client.delete("/sessions/s1/skills/周报流程").json()["deleted"] == "周报流程"
    assert client.get("/sessions/s1/skills").json()["session"] == []
    # 删不存在 → 404
    assert client.delete("/sessions/s1/skills/nope").status_code == 404


def test_mcp_add_list_remove(tmp_path):
    """MCP 端点接线：增（同名覆盖）/列/删；faked set_mcp 不真 spawn。"""
    from fastapi.testclient import TestClient
    app = _app(tmp_path)
    mgr = app.state.manager
    holder = type("H", (), {"capabilities": ["grounded-writing"], "model": "m", "mcp": []})()
    mgr.open = lambda sid, **k: holder
    mgr.set_mcp = lambda sid, mcp: (setattr(holder, "mcp", mcp), holder)[1]
    client = TestClient(app)
    assert client.get("/sessions/s1/mcp").json()["mcp"] == []
    r = client.post("/sessions/s1/mcp", json={"name": "fs", "command": "npx", "args": ["-y", "x"]})
    assert any(m["name"] == "fs" and m["command"] == "npx" for m in r.json()["mcp"])
    r2 = client.delete("/sessions/s1/mcp", params={"name": "fs"})
    assert r2.json()["mcp"] == []


def test_agui_rejects_bad_thread_id(tmp_path):
    from fastapi.testclient import TestClient
    client = TestClient(_app(tmp_path))
    r = client.post("/agui", json=_body("bad id!", "x"))
    assert r.status_code == 400   # _safe_sid 拒非法 thread_id


class _FakeEngineReasoning:
    """思考与正文分流：reasoning_delta → REASONING_MESSAGE_CHUNK。

    客户端 transformChunks 会合成 START/CONTENT，并物化成 role=reasoning 消息。
    """

    async def aprompt(self, text: str):
        yield SessionEvent(type="reasoning_delta", text="先看目录…")
        yield SessionEvent(type="text_delta", text="结论是")
        yield SessionEvent(type="agent_end")


def test_agui_streams_reasoning_separately(tmp_path):
    from fastapi.testclient import TestClient

    class _H:
        engine = _FakeEngineReasoning()
        capabilities = ["metric-query"]
        model = "m"

    app = _app(tmp_path)
    app.state.manager.open = lambda *a, **k: _H()
    r = TestClient(app).post(
        "/agui", json=_body("s1", "做X"), headers={"Accept": "text/event-stream"}
    )
    body = r.text
    assert "REASONING_MESSAGE_CHUNK" in body and "先看目录" in body
    assert "TEXT_MESSAGE_CHUNK" in body and "结论是" in body
    # 思考不能混进正文消息（两者 message_id 必须不同）
    assert "-think" in body
