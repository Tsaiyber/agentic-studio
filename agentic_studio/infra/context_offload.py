"""上下文工程中间件：大工具结果卸载到工作区（context engineering / context editing 前沿）。

**思路（workspace-as-state 的直接推论，架构不变量 7）**：真值落盘（Mirage VFS）是单一真相，
故 agent 的**对话上下文不必携带工具的全量输出**——超阈值的工具结果全文写进 `tool_outputs/`，
上下文里只留头部预览 + `read_file <path>` 指针。需要全文时 agent 再读盘（re-read on demand）。

**为何是 harness runtime 前沿**：
- 精简上下文 = 同样的窗口装下更长的任务轨迹 → 抬高「可操作复杂度上限」（北极星 §1）。
- **provider 无关**：在 harness 层做，不依赖 Anthropic 的 context-editing beta，DeepSeek 同样受益。
- **确定性、不丢真值**：不做 LLM 摘要（不引入曲解风险，契合保真头等关注点）；全文可逐字回取。
- 在 `wrap_tool_call` 层做（同人审闸），**只缩短当前这条 tool_result 的内容**，绝不动
  tool_use/tool_result 配对——安全。

与 deepagents 默认 `SummarizationMiddleware`（到窗口 0.85 时摘要历史）**互补而非重复**：
本中间件在结果**入历史前**就地卸载体量，摘要器负责历史整体压缩。只在 `infra/`（可 import lc）。
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from langchain.agents.middleware import AgentMiddleware, ToolCallRequest
from langchain_core.messages import ToolMessage

OFFLOAD_DIR = "tool_outputs"          # 落盘目录（VFS "/" ↔ workspace_root）
DEFAULT_MAX_CHARS = 8_000             # 约 2k token：正常摘要/节稿不触发，只截真正的大输出
DEFAULT_PREVIEW_CHARS = 1_500
# 回取通道本身不卸载（否则卸载→指针→read 全文→又超阈值卸载，成环）；ls/glob 通常也小。
DEFAULT_EXEMPT = frozenset({"read_file", "ls", "glob"})


def _content_text(content: Any) -> str:
    """从 LangChain 消息 content 取纯文本（str 或 content-block 列表）。"""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for blk in content:
            if isinstance(blk, str):
                parts.append(blk)
            elif isinstance(blk, dict) and blk.get("type") == "text":
                parts.append(str(blk.get("text", "")))
        return "".join(parts)
    return ""


class ToolResultOffload(AgentMiddleware):
    """超阈值工具结果全文落 workspace，上下文只留预览 + read_file 指针（provider 无关、确定性）。

    默认透明：结果不超阈值、或工具在 exempt 名单里 → 原样放行，行为与不挂完全一致。
    """

    name = "ToolResultOffload"

    def __init__(
        self,
        workspace_root: str,
        *,
        max_chars: int = DEFAULT_MAX_CHARS,
        preview_chars: int = DEFAULT_PREVIEW_CHARS,
        exempt: frozenset[str] = DEFAULT_EXEMPT,
    ) -> None:
        super().__init__()
        self._root = Path(workspace_root)
        self._max = max_chars
        self._preview = preview_chars
        self._exempt = exempt

    def _offload(self, name: str, cid: str, text: str) -> str:
        """全文写 workspace/tool_outputs/<name>-<cid8>.md；返回 VFS 相对读取路径。"""
        d = self._root / OFFLOAD_DIR
        d.mkdir(parents=True, exist_ok=True)
        stem = f"{name or 'tool'}-{(cid or 'x')[:8]}"
        (d / f"{stem}.md").write_text(text, encoding="utf-8")
        return f"/{OFFLOAD_DIR}/{stem}.md"

    def wrap_tool_call(
        self, request: ToolCallRequest, handler: Callable[[ToolCallRequest], Any]
    ) -> Any:
        result = handler(request)
        if not isinstance(result, ToolMessage):
            return result  # 只处理标准 ToolMessage（其它形态原样透传）
        tc = request.tool_call or {}
        name = tc.get("name", "")
        if name in self._exempt:
            return result
        text = _content_text(result.content)
        if len(text) <= self._max:
            return result
        path = self._offload(name, tc.get("id", ""), text)
        note = (
            f"{text[:self._preview]}\n\n"
            f"…[本工具结果过长（{len(text)} 字符）已卸载以精简上下文。"
            f"完整结果已存工作区 {path}；需要全文或其中的具体数字时，用 read_file 读它——"
            f"严禁凭上面的预览臆测被截断的内容。]"
        )
        return ToolMessage(
            content=note,
            tool_call_id=result.tool_call_id,
            name=result.name,
            status=result.status,
        )
