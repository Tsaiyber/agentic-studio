"""工具执行前的人审闸（harness.md §12 权限围栏；architecture §8 判断队列的同步形态）。

`HumanApprovalMiddleware` 在每次工具调用前问一个 approver 回调：放行则正常执行；否则回一条
error `ToolMessage`（agent 看到"被拒"自行改道，不崩）。approver 由会话**按回合注入**（桥到 UI）。

设计：中间件**常驻**但默认透明——`ApprovalGate.gated_tools` 为空时一律放行，行为与不挂闸一致。
只有 UI 把某些工具标为需审、且接了 approver 时才真正拦截。这层只在 `infra/`（可 import langchain）。
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from langchain.agents.middleware import AgentMiddleware, ToolCallRequest
from langchain_core.messages import ToolMessage

# approver(tool_name, args) -> bool（True=放行）。
Approver = Callable[[str, dict], bool]


class ApprovalGate:
    """按会话持有：哪些工具要审 + 当前回合的 approver（可热插拔，不必重建 agent）。"""

    def __init__(self, gated_tools: set[str] | None = None) -> None:
        self.gated_tools: set[str] = gated_tools or set()
        self._approver: Approver | None = None

    def set_approver(self, approver: Approver | None) -> None:
        self._approver = approver

    def decide(self, tool_name: str, args: dict) -> bool:
        # "*" = 审一切（UI 的「审批模式」开关用）；否则按名单。
        if "*" not in self.gated_tools and tool_name not in self.gated_tools:
            return True  # 未标记需审 → 放行
        if self._approver is None:
            return True  # 没接 UI（裸调试/CLI）→ 不拦，避免卡死
        return self._approver(tool_name, args)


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
