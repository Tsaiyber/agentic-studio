"""Anthropic prompt caching —— 给稳定前缀打一个缓存断点（成本/延迟，纯赚）。

Anthropic 的 prompt caching 必须**显式**在 content block 上标 `cache_control`，没有顶层开关。
请求的前缀顺序是 `tools → system → messages`，所以断点落在 **system 的最后一个 block**，
就把「工具 schema + system prompt」整段缓存住——这段每回合完全一致，正是最该缓存的部分
（deepagents 的 system prompt 加十几个工具的 JSON schema 通常几千 token）。

**为什么不缓存历史消息**：那需要每回合把断点往后挪，且缓存写入比普通输入贵 25%；
稳定前缀只写一次、之后回合全是缓存命中，收益/风险比好得多。先只做这一段。

**仅对 Anthropic 生效**（按 `_llm_type` 判别）。DeepSeek 是服务端自动上下文缓存，客户端无需动作；
其它 provider 不认 `cache_control`，故一律透传。低于最小可缓存长度（多数模型 1024 token）时
Anthropic 会静默忽略断点，不报错，因此无需自己判长度。
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from langchain.agents.middleware import AgentMiddleware, ModelRequest
from langchain_core.messages import SystemMessage

_EPHEMERAL = {"type": "ephemeral"}


def is_anthropic(model: Any) -> bool:
    """按 `_llm_type` 判别（ChatAnthropic → "anthropic-chat"），比 isinstance 稳、比字符串松。"""
    return getattr(model, "_llm_type", "") == "anthropic-chat"


def apply_cache_breakpoint(sm: SystemMessage | None) -> SystemMessage | None:
    """在 system message 的最后一个 block 上打缓存断点。

    返回新的 SystemMessage；若无需改动（空内容 / 已有断点 / 形状不认识）返回 None。
    幂等：已经有 `cache_control` 就不再打（Anthropic 最多 4 个断点，别浪费也别叠）。
    """
    if sm is None:
        return None
    content = sm.content

    if isinstance(content, str):
        if not content.strip():
            return None
        blocks: list[dict[str, Any]] = [{"type": "text", "text": content}]
    elif isinstance(content, list) and content:
        blocks = []
        for b in content:
            if isinstance(b, dict):
                if "cache_control" in b:
                    return None  # 已有断点 → 幂等返回
                blocks.append(dict(b))
            else:
                blocks.append({"type": "text", "text": str(b)})
    else:
        return None

    blocks[-1]["cache_control"] = dict(_EPHEMERAL)
    return SystemMessage(content=blocks)


class AnthropicPromptCache(AgentMiddleware):
    """`wrap_model_call`：Anthropic 会话给 tools+system 前缀加缓存断点；其余 provider 透传。"""

    name = "AnthropicPromptCache"

    def wrap_model_call(
        self, request: ModelRequest, handler: Callable[[ModelRequest], Any]
    ) -> Any:
        if not is_anthropic(request.model):
            return handler(request)
        cached = apply_cache_breakpoint(request.system_message)
        if cached is None:
            return handler(request)
        return handler(request.override(system_message=cached))
