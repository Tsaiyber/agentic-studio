"""HITL 权限审闸（infra/approval.py）：emitter 发请求 + 阻塞等 resolve；超时 deny（fail-safe）。"""

import threading

from agentic_studio.infra.approval import ApprovalGate


def test_ungated_passes():
    g = ApprovalGate()  # 无 gated_tools → 透明放行
    assert g.decide("run_python", {}) is True


def test_emitter_resolve_allow():
    g = ApprovalGate({"*"})
    seen = {}
    g.set_emitter(lambda rid, name, args: seen.update(req_id=rid, name=name))
    out = {}

    def run():
        out["ok"] = g.decide("run_python", {"code": "x"})

    t = threading.Thread(target=run)
    t.start()
    # emitter 已在 decide 里同步发出请求，seen 已填；裁决放行
    t_join_wait(t, until=lambda: "req_id" in seen)
    assert g.resolve(seen["req_id"], True) is True
    t.join(timeout=2)
    assert out["ok"] is True and seen["name"] == "run_python"


def test_emitter_resolve_deny():
    g = ApprovalGate({"run_python"})
    ids = []
    g.set_emitter(lambda rid, name, args: ids.append(rid))
    out = {}
    t = threading.Thread(target=lambda: out.update(ok=g.decide("run_python", {})))
    t.start()
    t_join_wait(t, until=lambda: ids)
    g.resolve(ids[0], False)
    t.join(timeout=2)
    assert out["ok"] is False


def test_timeout_denies_fail_safe():
    g = ApprovalGate({"*"})
    g.wait_timeout = 0.05           # 不 resolve → 超时
    g.set_emitter(lambda *a: None)
    assert g.decide("run_python", {}) is False   # 超时即 deny（fail-safe，不永久挂）


def test_resolve_unknown_req_returns_false():
    g = ApprovalGate({"*"})
    assert g.resolve("nope", True) is False


def t_join_wait(t: threading.Thread, *, until, tries: int = 200) -> None:
    """轮询等 until() 为真（decide 在别的线程里跑，emitter 是同步的，很快就填好）。"""
    import time
    for _ in range(tries):
        if until():
            return
        time.sleep(0.005)
