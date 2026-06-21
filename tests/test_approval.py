"""工具人审闸（infra/approval.py）—— 确定性单测，不需 LLM。"""

from types import SimpleNamespace

from langchain_core.messages import ToolMessage

from agentic_studio.infra.approval import ApprovalGate, HumanApprovalMiddleware


def _req(name: str = "gw_generate", args: dict | None = None):
    # 中间件只读 request.tool_call，用轻量 stub 即可（避开 ToolCallRequest 构造细节）。
    return SimpleNamespace(tool_call={"name": name, "args": args or {}, "id": "tc1"})


def test_gate_passes_when_not_listed():
    assert ApprovalGate().decide("gw_generate", {}) is True


def test_gate_named_only():
    g = ApprovalGate({"run_sql"})
    g.set_approver(lambda n, a: False)
    assert g.decide("run_sql", {}) is False  # 名单内 → 审 → 拒
    assert g.decide("read_doc", {}) is True  # 名单外 → 放行


def test_gate_wildcard():
    g = ApprovalGate({"*"})
    g.set_approver(lambda n, a: False)
    assert g.decide("anything", {}) is False
    g.set_approver(lambda n, a: True)
    assert g.decide("anything", {}) is True


def test_gate_no_approver_passes():
    # 没接 UI（CLI/裸跑）即便标了 * 也不拦，避免卡死
    assert ApprovalGate({"*"}).decide("x", {}) is True


def test_middleware_allow_calls_handler():
    g = ApprovalGate({"*"})
    g.set_approver(lambda n, a: True)
    sentinel = ToolMessage(content="ran", tool_call_id="tc1")
    out = HumanApprovalMiddleware(g).wrap_tool_call(_req(), lambda r: sentinel)
    assert out is sentinel


def test_middleware_deny_returns_error_and_skips_handler():
    g = ApprovalGate({"*"})
    g.set_approver(lambda n, a: False)
    called = {"v": False}

    def handler(_r):
        called["v"] = True
        return ToolMessage(content="ran", tool_call_id="tc1")

    out = HumanApprovalMiddleware(g).wrap_tool_call(_req(), handler)
    assert called["v"] is False
    assert isinstance(out, ToolMessage) and out.status == "error"
