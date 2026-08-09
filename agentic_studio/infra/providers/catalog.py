"""provider 模型目录：声明式 `model → {provider, tier, ctx, 成本, auth_env}`。

让 swarm **按档路由**（coordinator 用 frontier、leaf 用 cheap）+ 按 key 是否存在过滤可用模型。
- `tier`（frontier/mid/cheap）与 `auth_env` 是**准确**的路由依据。
- `context` 为近似公开值、`*_cost` 暂留 0（按需校正），路由不依赖它们。
新模型 = 往 CATALOG 加一行。
"""

from __future__ import annotations

import os
from dataclasses import dataclass

TIER_ORDER = ("frontier", "mid", "cheap")  # 回退优先级


@dataclass(frozen=True)
class ModelInfo:
    id: str          # "provider:model"，与 llm.resolve_model 一致
    provider: str
    tier: str        # frontier / mid / cheap
    auth_env: str    # 持 key 的环境变量
    context: int = 0      # 近似上下文窗口
    in_cost: float = 0.0  # $/Mtok（近似，待填）
    out_cost: float = 0.0
    # —— 最前沿模型配置（llm.resolve_model 据此装配，见 llm.py）——
    adaptive: bool = False  # True=省 temperature（Opus 4.8/Sonnet 5/Fable 5 传之会 400）
    #                         + adaptive thinking + output_config.effort（模型自决思考深度）
    effort: str = ""        # 默认思考深度；空=不设。anthropic：output_config.effort
    #                         （low/medium/high/xhigh/max）；deepseek v4：reasoning_effort
    #                         （仅 low/high/max，空 → thinking 关闭）。Haiku/旧 Sonnet 无


_M = ModelInfo
# 2026-07 刷新到最前沿：Opus 4.8（1M ctx）/ Sonnet 5 / Haiku 4.5。adaptive 模型走 adaptive thinking
# + effort（不再传 temperature）；成本为公开 $/Mtok。新模型 = 往 CATALOG 加一行。
# 2026-08-09 DeepSeek 迁 V4：`deepseek-chat`(V3)/`deepseek-reasoner`(R1) 已从官方 /models 与
# 定价页下线，替换为 v4-flash / v4-pro（均 1M ctx、384K 输出上限、原生 thinking 模式）。
# 成本按官方定价页的 **cache-miss** 输入价（缓存命中价另低两个量级，估算不区分）。
CATALOG: dict[str, ModelInfo] = {
    m.id: m
    for m in (
        _M("anthropic:claude-opus-4-8", "anthropic", "frontier", "ANTHROPIC_API_KEY",
           1_000_000, 5.0, 25.0, adaptive=True, effort="high"),
        _M("anthropic:claude-sonnet-5", "anthropic", "mid", "ANTHROPIC_API_KEY",
           1_000_000, 3.0, 15.0, adaptive=True, effort="medium"),
        _M("anthropic:claude-haiku-4-5", "anthropic", "cheap", "ANTHROPIC_API_KEY",
           200_000, 1.0, 5.0),  # Haiku 4.5：不支持 effort/adaptive thinking，仍走 temperature
        _M("openai:gpt-4o", "openai", "mid", "OPENAI_API_KEY", 128_000, 2.5, 10.0),
        _M("deepseek:deepseek-v4-pro", "deepseek", "mid", "DEEPSEEK_API_KEY",
           1_000_000, 0.435, 0.87, effort="high"),
        _M("deepseek:deepseek-v4-flash", "deepseek", "cheap", "DEEPSEEK_API_KEY",
           1_000_000, 0.14, 0.28, effort="low"),
    )
}

# swarm 角色 → 期望档（multi-agent.md §3）
ROLE_TIER = {"coordinator": "frontier", "worker": "mid", "leaf": "cheap"}


def get(model_id: str) -> ModelInfo | None:
    return CATALOG.get(model_id)


def estimate_cost(model_id: str, in_tokens: int, out_tokens: int) -> float | None:
    """按目录 $/Mtok 估算一次调用/回合的成本（美元，近似）。无成本数据或未知模型 → None。"""
    m = CATALOG.get(model_id)
    if m is None or (m.in_cost == 0.0 and m.out_cost == 0.0):
        return None
    return round(in_tokens / 1e6 * m.in_cost + out_tokens / 1e6 * m.out_cost, 6)


def list_models(*, tier: str | None = None, provider: str | None = None) -> list[ModelInfo]:
    return [
        m for m in CATALOG.values()
        if (tier is None or m.tier == tier) and (provider is None or m.provider == provider)
    ]


def is_available(m: ModelInfo) -> bool:
    """该模型的 API key 是否在环境里。"""
    return bool(os.environ.get(m.auth_env))


def available(tier: str | None = None) -> list[ModelInfo]:
    return [m for m in list_models(tier=tier) if is_available(m)]


def pick(role: str, *, fallback: bool = True) -> str | None:
    """按角色挑可用模型 id；期望档无则按 frontier>mid>cheap 回退（fallback=False 不回退）。"""
    want = ROLE_TIER.get(role, role)  # 也接受直接传 tier
    cands = available(want)
    if cands:
        return cands[0].id
    if not fallback:
        return None
    for t in TIER_ORDER:
        cands = available(t)
        if cands:
            return cands[0].id
    return None
