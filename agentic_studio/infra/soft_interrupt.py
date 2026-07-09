"""软中断：把消息在 agent loop 的安全点注入运行中的会话（multi-agent.md §2.1）。

借 jcode `SOFT_INTERRUPT.md`：消息进每会话 inbox，在**注入点 D**（每次模型调用前、上一轮工具
结果已入历史之后）合并成一条 user message 追加进 messages —— 守住 Anthropic「tool_use 必须紧跟
tool_result」的配对约束（before_model 永远在工具结果之后、下次模型调用之前跑，是天然安全点）。

一套管子三用：① agent 间通信投递（DM/broadcast/plan/lifecycle）② 判断队列 GATE② 注入
③ 用户中途插话。只在 `infra/`（可 import langchain）。
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from langchain.agents.middleware import AgentMiddleware, ToolCallRequest
from langchain_core.messages import HumanMessage


class RunCancelled(Exception):
    """用户取消了本回合。在安全点抛出，由引擎转成 `cancelled` 事件（不是 error）。"""


class CancelToken:
    """线程安全的取消标志（每会话一个）。

    置位方：UI 的停止按钮（`POST /sessions/{sid}/cancel`）或 SSE 断流（消费方关闭）。
    检查方：中间件在**安全点**检查——注入点 D（每次模型调用前）与点 C（每个工具执行前）。
    这样取消不会撕裂 tool_use/tool_result 配对，也不必等整回合跑完。
    """

    def __init__(self) -> None:
        self._ev = threading.Event()

    def cancel(self) -> None:
        self._ev.set()

    def reset(self) -> None:
        self._ev.clear()

    def is_cancelled(self) -> bool:
        return self._ev.is_set()

    def raise_if_cancelled(self) -> None:
        if self._ev.is_set():
            raise RunCancelled("用户已停止本回合")


class Inbox:
    """每会话一个的线程安全注入队列。post 来自任意线程（server/comms/其它 agent）。"""

    def __init__(self) -> None:
        self._items: list[dict] = []
        self._lock = threading.Lock()

    def post(self, text: str, *, urgent: bool = False, source: str = "") -> None:
        with self._lock:
            self._items.append({"text": text, "urgent": urgent, "source": source})

    def drain(self) -> list[dict]:
        with self._lock:
            items, self._items = self._items, []
            return items

    def pending(self) -> bool:
        with self._lock:
            return bool(self._items)


def _format(item: dict) -> str:
    src = item.get("source") or ""
    text = item.get("text", "")
    return f"[{src}] {text}" if src else text


class SoftInterruptMiddleware(AgentMiddleware):
    """注入 + 取消，共用同两个安全点。

    - **注入点 D**（`before_model`：上一轮工具结果已入历史、下次模型调用之前）：drain inbox →
      合并成一条 user message 追加。inbox 为空时返回 None（透明，行为不变）。
    - **点 C**（`wrap_tool_call`：每个工具执行之前）：只查取消，不注入——让长工具序列能早停，
      不必等到下次模型调用。

    取消在这两处抛 `RunCancelled`，因此永远落在 tool_use/tool_result 配对之外，不会撕裂历史。
    """

    name = "SoftInterruptMiddleware"

    def __init__(self, inbox: Inbox, cancel: CancelToken | None = None) -> None:
        super().__init__()
        self._inbox = inbox
        self._cancel = cancel

    def before_model(self, state: Any, runtime: Any) -> dict[str, Any] | None:
        if self._cancel is not None:
            self._cancel.raise_if_cancelled()   # 安全点 D
        items = self._inbox.drain()
        if not items:
            return None
        text = "\n\n".join(_format(i) for i in items)
        return {"messages": [HumanMessage(content=text)]}

    def wrap_tool_call(
        self, request: ToolCallRequest, handler: Callable[[ToolCallRequest], Any]
    ) -> Any:
        if self._cancel is not None:
            self._cancel.raise_if_cancelled()   # 安全点 C：工具执行前
        return handler(request)
