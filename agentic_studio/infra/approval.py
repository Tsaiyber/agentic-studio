"""工具执行前的人审闸（harness.md §12 权限围栏；architecture §8 判断队列的同步形态）。

`HumanApprovalMiddleware` 在每次工具调用前问一个 approver 回调：放行则正常执行；否则回一条
error `ToolMessage`（agent 看到"被拒"自行改道，不崩）。approver 由会话**按回合注入**（桥到 UI）。

设计：中间件**常驻**但默认透明——`ApprovalGate.gated_tools` 为空时一律放行，行为与不挂闸一致。
只有 UI 把某些工具标为需审、且接了 approver 时才真正拦截。这层只在 `infra/`（可 import langchain）。
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from langchain.agents.middleware import AgentMiddleware, ToolCallRequest
from langchain_core.messages import ToolMessage

# approver(tool_name, args) -> bool（True=放行）。
Approver = Callable[[str, dict], bool]
# emitter(req_id, name, args)：发 approval_request 供前端裁决。
Emitter = Callable[[str, str, dict], None]


class ApprovalGate:
    """按会话持有：哪些工具要审 + 当前回合的裁决通道（approver/emitter，可热插拔，不必重建 agent）。

    两条裁决通道：
    - **emitter（/agui HITL 往返）**：decide 命中 gated → 发 approval_request，**阻塞等前端裁决**；
      120s 超时 → deny（fail-safe：任一环坏也不永久挂，失败即安全）。
    - **approver（WS 同步回调）**：旧路径，兼容保留。
    """

    def __init__(self, gated_tools: set[str] | None = None) -> None:
        self.gated_tools: set[str] = gated_tools or set()
        self._approver: Approver | None = None
        self._emitter: Emitter | None = None
        self._pending: dict[str, dict] = {}   # req_id → {event, decision}
        self._counter = 0
        self._lock = threading.Lock()
        self.wait_timeout: float = 120.0      # HITL 等裁决超时（秒）→ 超时 deny（fail-safe）

    def set_approver(self, approver: Approver | None) -> None:
        self._approver = approver

    def set_emitter(self, emitter: Emitter | None) -> None:
        """接 /agui HITL：由 aprompt 把「推事件到 SSE 流」的回调注入（回合间可清）。"""
        self._emitter = emitter

    def decide(self, tool_name: str, args: dict) -> bool:
        # "*" = 审一切（UI 的「审批模式」开关用）；否则按名单。
        if "*" not in self.gated_tools and tool_name not in self.gated_tools:
            return True  # 未标记需审 → 放行
        if self._emitter is not None:
            # /agui HITL：发请求 + 阻塞等前端裁决；120s 超时 → deny（fail-safe，不永久挂）。
            req_id = self._next_id()
            ev = threading.Event()
            with self._lock:
                self._pending[req_id] = {"event": ev, "decision": False}
            self._emitter(req_id, tool_name, args)
            ev.wait(self.wait_timeout)
            with self._lock:
                d = self._pending.pop(req_id, {"decision": False})
            return bool(d.get("decision"))
        if self._approver is not None:
            return self._approver(tool_name, args)  # WS 兼容路径
        return True  # 没接 UI（裸调试/CLI）→ 不拦，避免卡死

    def resolve(self, req_id: str, ok: bool) -> bool:
        """前端裁决一个待决请求（ok=放行）。返回是否命中（防重复/过期 req_id）。"""
        with self._lock:
            p = self._pending.get(req_id)
            if p is None:
                return False
            p["decision"] = ok
            p["event"].set()
            return True

    def _next_id(self) -> str:
        with self._lock:
            self._counter += 1
            return f"appr-{self._counter}"


class HumanApprovalMiddleware(AgentMiddleware):
    """每次工具调用前过 `gate`。同步 hook，契合引擎"工作线程跑一回合"的模型。"""

    name = "HumanApprovalMiddleware"

    def __init__(self, gate: ApprovalGate) -> None:
        super().__init__()
        self._gate = gate

    def wrap_tool_call(
        self, request: ToolCallRequest, handler: Callable[[ToolCallRequest], Any]
    ) -> Any:
        tc = request.tool_call or {}
        name = tc.get("name", "")
        args = tc.get("args", {}) or {}
        if self._gate.decide(name, args):
            return handler(request)
        return ToolMessage(
            content=f"用户拒绝执行工具「{name}」。请勿重试该调用；改用其它方式或向用户说明。",
            tool_call_id=tc.get("id", ""),
            status="error",
            name=name,
        )
