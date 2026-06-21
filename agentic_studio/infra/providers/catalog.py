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


_M = ModelInfo
CATALOG: dict[str, ModelInfo] = {
    m.id: m
    for m in (
        _M("anthropic:claude-opus-4-8", "anthropic", "frontier", "ANTHROPIC_API_KEY", 200_000),
        _M("anthropic:claude-sonnet-4-6", "anthropic", "mid", "ANTHROPIC_API_KEY", 200_000),
        _M("anthropic:claude-haiku-4-5-20251001", "anthropic", "cheap", "ANTHROPIC_API_KEY"),
        _M("openai:gpt-4o", "openai", "mid", "OPENAI_API_KEY", 128_000),
        _M("deepseek:deepseek-reasoner", "deepseek", "mid", "DEEPSEEK_API_KEY", 64_000),
        _M("deepseek:deepseek-chat", "deepseek", "cheap", "DEEPSEEK_API_KEY", 64_000),
    )
}

# swarm 角色 → 期望档（multi-agent.md §3）
ROLE_TIER = {"coordinator": "frontier", "worker": "mid", "leaf": "cheap"}


def get(model_id: str) -> ModelInfo | None:
    return CATALOG.get(model_id)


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
