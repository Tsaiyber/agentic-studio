"""SessionEngine Protocol —— deepagents 的隔离边界（架构 §2.5 支线 E）。

本文件**不导入 deepagents**。定义本项目自己的会话接口；deepagents 的具体实现
放在 infra/deepagents_engine.py（依赖 [agent]+[vfs] extra）。core/tools/skills/session/cli
只依赖此抽象，未来可整体换裸 LangGraph（B1b 退路）而不动业务层。

**v0.1 同步**（架构 §11.3 as-built 决策）：Mirage `LangchainWorkspace` 的 fs 方法是
`asyncio.run()` 同步包装，故会话用同步 `.invoke()/.stream()` 驱动，prompt() 是同步生成器；
不可用 `.ainvoke()`（会在运行中的事件循环里再调 asyncio.run 而报错）。异步化留待后续。

事件流贴近通用 coding-agent harness 形态（turn_start/text_delta/tool_*/agent_end，架构 §2.3）。
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, runtime_checkable

EventType = Literal[
    "turn_start",
    "text_delta",
    "reasoning_delta",  # 模型的思考增量（Anthropic thinking / DeepSeek reasoning_content）
    "tool_start",
    "tool_args",  # 工具调用参数的流式增量（tool_start 后即发）→ 消费方实时显示工具目标
    "tool_end",
    "agent_end",
    "cancelled",  # 用户在安全点停止了本回合（区别于 error：不是故障）
    "error",
    "permission_request",  # 工具执行前请求人审；消费方回 permission_decision
    "usage",  # 回合末的用量/成本核算：data={model,input,output,cost}（观测/成本闭环，roadmap E2）
    "approval_request",  # HITL：工具执行前请消费方裁决 data={req_id,name,args}；回 gate.resolve
]


@dataclass
class SessionEvent:
    """会话运行期的一个流式事件。"""

    type: EventType
    text: str = ""  # text_delta 的增量；error 的消息
    tool_name: str = ""  # tool_start / tool_end
    tool_call_id: str = ""  # tool_start / tool_end：关联同一次调用（多工具时按它配对 args）
    is_error: bool = False  # tool_end
    data: dict[str, Any] = field(default_factory=dict)


@runtime_checkable
class SessionEngine(Protocol):
    """一次隔离会话的运行接口。一个实例 == 一个隔离 session。

    持久化协调（架构 §2.5 支线 A）：工作区文件落 Mirage VFS（单一真相）；会话线程态由
    实现内部 checkpointer 持有；snapshot() 须把二者一并打包，便于跨进程恢复。
    """

    @property
    def session_id(self) -> str: ...

    def prompt(self, message: str) -> Iterator[SessionEvent]:
        """投入一条用户消息，同步流式产出事件直到 agent_end。"""
        ...

    def history(self) -> list[dict[str, str]]:
        """本线程可见对话历史（供 UI 续跑恢复；实现可选，默认空列表）。"""
        ...

    def snapshot(self, path: str) -> None:
        """把工作区 + 会话线程态序列化到 path（跨进程恢复）。"""
        ...

    def close(self) -> None:
        """释放资源（VFS、连接等）。"""
        ...
