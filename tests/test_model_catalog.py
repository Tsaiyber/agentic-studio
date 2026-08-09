"""provider 模型目录（infra/providers/catalog.py）—— 确定性单测。"""

from agentic_studio.infra.providers import catalog


def test_get_and_list():
    assert catalog.get("deepseek:deepseek-v4-flash").tier == "cheap"
    assert catalog.get("nope") is None
    assert all(m.provider == "anthropic" for m in catalog.list_models(provider="anthropic"))
    assert all(m.tier == "frontier" for m in catalog.list_models(tier="frontier"))


def test_available_filters_by_key(monkeypatch):
    for env in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "DEEPSEEK_API_KEY"):
        monkeypatch.delenv(env, raising=False)
    assert catalog.available() == []
    assert catalog.pick("coordinator") is None  # 无 key → 无可用


def test_pick_role_routing(monkeypatch):
    for env in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "DEEPSEEK_API_KEY"):
        monkeypatch.delenv(env, raising=False)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "x")
    assert catalog.pick("leaf") == "deepseek:deepseek-v4-flash"  # cheap 档
    # coordinator 想要 frontier，但只有 deepseek → 回退到可用（deepseek）
    assert catalog.pick("coordinator").startswith("deepseek:")
    assert catalog.pick("coordinator", fallback=False) is None  # 不回退则无 frontier
    # 有 anthropic key → frontier 可用
    monkeypatch.setenv("ANTHROPIC_API_KEY", "y")
    assert catalog.pick("coordinator") == "anthropic:claude-opus-4-8"
