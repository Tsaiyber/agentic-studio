"""模型解析 —— 把 "provider:model" 解析成 deepagents / workflow 可用的 model（provider-aware）。

deepagents `model=` 接受 str（走 langchain init_chat_model）或 BaseChatModel 实例。
- **deepseek**：用 **langchain-deepseek 的 `ChatDeepSeek`**（不是裸 ChatOpenAI）。理由是硬的：
  ChatOpenAI 明文只对齐官方 OpenAI 规范，**第三方非标响应字段（含 `reasoning_content`）直接
  丢弃**，实测上游返回 31 个思考分片、langchain 侧 `additional_kwargs` 全空；langchain 官方
  指引即换用 provider 专用包。V4 起原生带 thinking（**默认开、effort=high**）——本层显式定档，
  不吃隐式默认：有档 → `reasoning_effort`（仅 low/high/max）；无档 → `thinking.type=disabled`。
- **anthropic**：**按目录装配最前沿配置**（见 providers/catalog.py）——
  - adaptive 档（Opus 4.8 / Sonnet 5 / Fable 5 等）：**省略 temperature**（这些模型传
    temperature/top_p/top_k 会 400）、启用 **adaptive thinking**（模型自决思考深度、工具间自动
    interleave）+ **output_config.effort**（思考深度）；给足 max_tokens 容纳思考+输出。
  - 非 adaptive 档（Haiku 4.5 / 旧 Sonnet）：仍传 temperature（这些模型接受且需要）。
- **其余**（openai / google …）：返回 str，交给 init_chat_model（temperature 在外层施加）。

⚠️ 架构 §2.5-D：DeepSeek 属"国产模型"路线，deepagents 重 harness 对其工具调用/结构化输出
稳定性的依赖是已知风险。现役 id 为 `deepseek-v4-flash`(cheap 档) / `deepseek-v4-pro`(mid 档)；
旧的 `deepseek-chat`(V3) / `deepseek-reasoner`(R1) 已从官方 /models 与定价页下线（2026-08）。
"""

from __future__ import annotations

import os
import re
from typing import Any

DEEPSEEK_DEFAULT_BASE = "https://api.deepseek.com"
DEEPSEEK_DEFAULT_MODEL = "deepseek-v4-flash"
# DeepSeek V4 的 reasoning_effort 只认这三档（无 "none"/"minimal"；关思考走 thinking.type=disabled）
_DEEPSEEK_EFFORTS = ("low", "high", "max")

# 思考深度总闸（env）：off/none/disabled=关思考；否则为档位名，按 provider 各自映射。
# 优先级 = 调用方显式参数 > AS_EFFORT > 目录默认。坏值就近回落，不静默拆闸。
EFFORT_ENV = "AS_EFFORT"
_THINKING_OFF = ("off", "none", "disabled", "no", "0", "false")


def _resolve_effort(spec: str, effort: str | None, *, fallback: str = "") -> str:
    """定出该次调用的思考档。返回 "" 表示「关思考 / 不设档」。

    `fallback` 是目录未收录时的兜底（anthropic 对未知新模型保守当 high，见
    `_anthropic_is_adaptive`）。
    """
    from agentic_studio.infra.providers import catalog

    if effort is None:
        effort = os.environ.get(EFFORT_ENV)
    if effort is None:
        info = catalog.get(spec)
        effort = info.effort if info is not None else fallback
    eff = (effort or "").strip().lower()
    return "" if eff in _THINKING_OFF else eff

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


def _deepseek_thinking(spec: str, effort: str | None) -> dict[str, Any]:
    """DeepSeek V4 的思考档 → ChatDeepSeek 构造参数（三级优先见 `_resolve_effort`）。

    V4 起 thinking **默认开且 effort=high**，对工具循环是成倍的 token 与延迟；故这里总是显式
    定档，不吃隐式默认：有档 → `reasoning_effort`（一等字段）；无档 →
    `extra_body={"thinking": {"type": "disabled"}}`（DeepSeek 私有扩展，非 OpenAI 字段）。
    非法档位（如 anthropic 的 medium/xhigh）就近回落，不把坏值发给上游。
    """
    eff = _resolve_effort(spec, effort)
    if not eff:
        return {"extra_body": {"thinking": {"type": "disabled"}}}
    if eff not in _DEEPSEEK_EFFORTS:
        eff = "max" if eff == "xhigh" else ("high" if eff == "medium" else "low")
    return {"reasoning_effort": eff}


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
        eff = _resolve_effort(spec, effort, fallback=default_effort)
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
    """spec 形如 'deepseek:deepseek-v4-flash' / 'anthropic:claude-opus-4-8' / 'openai:gpt-...'。

    `effort`（思考深度）对 adaptive 档 anthropic 与 deepseek v4 生效，三级优先：
    **本参数 > 环境变量 `AS_EFFORT` > 目录默认**；`off`/`none`/`disabled` = 关思考。
    `max_tokens` 仅 anthropic。其余 provider 两者都忽略。
    """
    provider, _, name = spec.partition(":")
    provider = provider.lower()

    if provider == "deepseek":
        # ChatDeepSeek（非裸 ChatOpenAI）：只有它会把 reasoning_content 提进
        # additional_kwargs，思考外露（reasoning_delta）才有得可取。注意入参名是 api_base。
        from langchain_deepseek import ChatDeepSeek

        return ChatDeepSeek(
            model=name or DEEPSEEK_DEFAULT_MODEL,
            api_base=os.environ.get("DEEPSEEK_BASE_URL", DEEPSEEK_DEFAULT_BASE),
            api_key=os.environ.get("DEEPSEEK_API_KEY"),
            temperature=temperature,
            stream_usage=True,  # 流式回合末带 usage_metadata（观测/成本闭环，E2）
            **_deepseek_thinking(spec, effort),  # 显式定思考档，不吃 V4 的默认 high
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
