"""模型解析 —— 把 "provider:model" 解析成 deepagents / workflow 可用的 model（provider-aware）。

deepagents `model=` 接受 str（走 langchain init_chat_model）或 BaseChatModel 实例。
- **deepseek**：走 OpenAI 兼容端点（DeepSeek API 与 OpenAI 兼容），用 langchain-openai 的
  ChatOpenAI + base_url，**无需额外依赖**，返回实例（temperature 适用）。
- **anthropic**：**按目录装配最前沿配置**（见 providers/catalog.py）——
  - adaptive 档（Opus 4.8 / Sonnet 5 / Fable 5 等）：**省略 temperature**（这些模型传
    temperature/top_p/top_k 会 400）、启用 **adaptive thinking**（模型自决思考深度、工具间自动
    interleave）+ **output_config.effort**（思考深度）；给足 max_tokens 容纳思考+输出。
  - 非 adaptive 档（Haiku 4.5 / 旧 Sonnet）：仍传 temperature（这些模型接受且需要）。
- **其余**（openai / google …）：返回 str，交给 init_chat_model（temperature 在外层施加）。

⚠️ 架构 §2.5-D：DeepSeek 属"国产模型"路线，deepagents 重 harness 对其工具调用/结构化输出
稳定性的依赖是已知风险。`deepseek-chat`(V3) 支持 function calling；`deepseek-reasoner`(R1)
工具调用支持弱，不建议跑 agentic loop。
"""

from __future__ import annotations

import os
import re
from typing import Any

DEEPSEEK_DEFAULT_BASE = "https://api.deepseek.com"

# adaptive-thinking 档需给足输出上限（容纳思考 + 工具调用 + 正文；引擎走 streaming 不惧 HTTP 超时）
_ADAPTIVE_MAX_TOKENS = 32_000

# 未在目录中的 anthropic 模型：按名判断是否 adaptive 档（防对新模型误传 temperature 触 400）
_ADAPTIVE_NAME = re.compile(r"(opus-4-(?:[7-9]|\d\d)|sonnet-5|fable|mythos)", re.IGNORECASE)


def _anthropic_is_adaptive(spec: str, name: str) -> tuple[bool, str]:
    """该 anthropic 模型是否走 adaptive 档 + 默认 effort。目录优先，未收录则按名判断。"""
    from agentic_studio.infra.providers import catalog

    info = catalog.get(spec)
    if info is not None:
        return info.adaptive, info.effort
    return bool(_ADAPTIVE_NAME.search(name)), "high"  # 未收录的新模型：保守当作最前沿 adaptive


def _build_anthropic(name: str, *, temperature: float, effort: str | None,
                     max_tokens: int | None, spec: str) -> Any:
    """按最前沿配置装配 ChatAnthropic（经 init_chat_model；lc-anthropic 原生支持 thinking）。"""
    from langchain.chat_models import init_chat_model

    adaptive, default_effort = _anthropic_is_adaptive(spec, name)
    kwargs: dict[str, Any] = {"stream_usage": True}  # 流式回合末带 usage（观测/成本闭环，E2）
    if adaptive:
        # 省 temperature（否则 400）；adaptive thinking + effort；给足 max_tokens。
        # langchain-anthropic 1.4+ 原生支持 output_config 字段（effort 直传，非 model_kwargs）。
        kwargs["thinking"] = {"type": "adaptive"}
        eff = effort or default_effort
        if eff:
            kwargs["output_config"] = {"effort": eff}
        kwargs["max_tokens"] = max_tokens or _ADAPTIVE_MAX_TOKENS
    else:
        kwargs["temperature"] = temperature  # Haiku/旧 Sonnet：接受 temperature
        if max_tokens:
            kwargs["max_tokens"] = max_tokens
    return init_chat_model(name, model_provider="anthropic", **kwargs)


def resolve_model(
    spec: str,
    *,
    temperature: float = 0.0,
    effort: str | None = None,
    max_tokens: int | None = None,
) -> Any:
    """spec 形如 'deepseek:deepseek-chat' / 'anthropic:claude-opus-4-8' / 'openai:gpt-...'。

    `effort`/`max_tokens` 仅对 adaptive 档 anthropic 生效（覆盖目录默认）；其余 provider 忽略。
    """
    provider, _, name = spec.partition(":")
    provider = provider.lower()

    if provider == "deepseek":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model=name or "deepseek-chat",
            base_url=os.environ.get("DEEPSEEK_BASE_URL", DEEPSEEK_DEFAULT_BASE),
            api_key=os.environ.get("DEEPSEEK_API_KEY"),
            temperature=temperature,
            stream_usage=True,  # 流式回合末带 usage_metadata（观测/成本闭环，E2）
        )

    if provider == "anthropic":
        return _build_anthropic(
            name, temperature=temperature, effort=effort, max_tokens=max_tokens, spec=spec
        )

    # 其余 provider（openai / google …）交给 init_chat_model（temperature 在 get_chat_model 施加）
    return spec


def get_chat_model(
    spec: str,
    *,
    temperature: float = 0.3,
    effort: str | None = None,
    max_tokens: int | None = None,
) -> Any:
    """总是返回可直接 .invoke/.ainvoke 的 chat model（workflow 编排器用，非 deepagents 路径）。

    deepseek → ChatOpenAI 实例；anthropic → 最前沿配置实例；其余 → init_chat_model(spec)。
    """
    m = resolve_model(spec, temperature=temperature, effort=effort, max_tokens=max_tokens)
    if isinstance(m, str):
        from langchain.chat_models import init_chat_model

        return init_chat_model(m, temperature=temperature)
    return m
