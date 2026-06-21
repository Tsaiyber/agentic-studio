"""软中断：把消息在 agent loop 的安全点注入运行中的会话（multi-agent.md §2.1）。

借 jcode `SOFT_INTERRUPT.md`：消息进每会话 inbox，在**注入点 D**（每次模型调用前、上一轮工具
结果已入历史之后）合并成一条 user message 追加进 messages —— 守住 Anthropic「tool_use 必须紧跟
tool_result」的配对约束（before_model 永远在工具结果之后、下次模型调用之前跑，是天然安全点）。

一套管子三用：① agent 间通信投递（DM/broadcast/plan/lifecycle）② 判断队列 GATE② 注入
③ 用户中途插话。只在 `infra/`（可 import langchain）。
"""

from __future__ import annotations

import threading
from typing import Any

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import HumanMessage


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
    """before_model（注入点 D）drain inbox → 合并成一条 user message 追加。

    inbox 为空时返回 None（透明，行为不变）。urgent 的「工具间中止（点 C）」留后续，
    默认全部走点 D —— 最稳、不违反 tool_use/tool_result 配对。
    """

    name = "SoftInterruptMiddleware"

    def __init__(self, inbox: Inbox) -> None:
        super().__init__()
        self._inbox = inbox

    def before_model(self, state: Any, runtime: Any) -> dict[str, Any] | None:
        items = self._inbox.drain()
        if not items:
            return None
        text = "\n\n".join(_format(i) for i in items)
        return {"messages": [HumanMessage(content=text)]}
