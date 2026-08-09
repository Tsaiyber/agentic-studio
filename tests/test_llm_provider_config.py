"""provider-aware 模型装配（infra/llm.py）—— adaptive thinking + effort、no-temperature。"""

import pytest

from agentic_studio.infra.llm import resolve_model


def test_openai_returns_spec_str():
    # 非 deepseek/anthropic → 返回 str，交给 init_chat_model
    assert resolve_model("openai:gpt-4o") == "openai:gpt-4o"


def test_deepseek_builds_chatdeepseek_with_temperature(monkeypatch):
    """必须是 ChatDeepSeek 而非裸 ChatOpenAI —— 后者明文丢弃 reasoning_content。"""
    pytest.importorskip("langchain_deepseek")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "x")
    m = resolve_model("deepseek:deepseek-v4-flash", temperature=0.0)
    assert m.__class__.__name__ == "ChatDeepSeek"
    assert m.temperature == 0.0  # deepseek 接受并需要 temperature


def test_deepseek_v4_thinking_effort_from_catalog(monkeypatch):
    """V4 的 thinking 默认开且 effort=high；本层必须显式定档，否则工具循环白烧 token。"""
    pytest.importorskip("langchain_deepseek")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "x")
    assert resolve_model("deepseek:deepseek-v4-flash").reasoning_effort == "low"   # 目录 cheap 档
    assert resolve_model("deepseek:deepseek-v4-pro").reasoning_effort == "high"    # 目录 mid 档


def test_deepseek_effort_override_and_illegal_value_falls_back(monkeypatch):
    pytest.importorskip("langchain_deepseek")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "x")
    assert resolve_model("deepseek:deepseek-v4-flash", effort="max").reasoning_effort == "max"
    # DeepSeek 只认 low/high/max；anthropic 档位就近回落，不把坏值发给上游
    assert resolve_model("deepseek:deepseek-v4-pro", effort="medium").reasoning_effort == "high"
    assert resolve_model("deepseek:deepseek-v4-pro", effort="xhigh").reasoning_effort == "max"


def test_deepseek_unknown_model_disables_thinking(monkeypatch):
    """未收录（无档）→ 关思考，而不是继承 DeepSeek 的隐式 high。"""
    pytest.importorskip("langchain_deepseek")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "x")
    m = resolve_model("deepseek:some-future-model")
    assert m.reasoning_effort is None
    assert dict(m.extra_body) == {"thinking": {"type": "disabled"}}


def test_deepseek_thinking_reaches_request_payload(monkeypatch):
    """验真接口：档位得真出现在发给上游的 payload 里（构造参数对不等于请求体对）。"""
    pytest.importorskip("langchain_openai")
    from langchain_core.messages import HumanMessage

    monkeypatch.setenv("DEEPSEEK_API_KEY", "x")
    on = resolve_model("deepseek:deepseek-v4-flash")._get_request_payload(
        [HumanMessage("hi")], stop=None
    )
    assert on["reasoning_effort"] == "low"
    off = resolve_model("deepseek:some-future-model")._get_request_payload(
        [HumanMessage("hi")], stop=None
    )
    assert off["extra_body"] == {"thinking": {"type": "disabled"}}
    assert "reasoning_effort" not in off


def test_as_effort_env_overrides_catalog(monkeypatch):
    """AS_EFFORT 是思考深度总闸：压过目录默认，但压不过调用方显式参数。"""
    pytest.importorskip("langchain_deepseek")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "x")
    monkeypatch.setenv("AS_EFFORT", "max")
    assert resolve_model("deepseek:deepseek-v4-flash").reasoning_effort == "max"  # 压过目录 low
    assert resolve_model("deepseek:deepseek-v4-flash", effort="low").reasoning_effort == "low"


def test_as_effort_env_can_disable_thinking(monkeypatch):
    pytest.importorskip("langchain_deepseek")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "x")
    for off in ("off", "none", "disabled", "0"):
        monkeypatch.setenv("AS_EFFORT", off)
        m = resolve_model("deepseek:deepseek-v4-pro")  # 目录 high，被总闸关掉
        assert m.reasoning_effort is None, off
        assert dict(m.extra_body) == {"thinking": {"type": "disabled"}}, off


def test_as_effort_env_applies_to_anthropic_too(monkeypatch):
    pytest.importorskip("langchain_anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setenv("AS_EFFORT", "low")
    m = resolve_model("anthropic:claude-opus-4-8")  # 目录 high
    assert dict(m.output_config)["effort"] == "low"


def test_anthropic_adaptive_omits_temperature_uses_thinking_effort(monkeypatch):
    pytest.importorskip("langchain_anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    m = resolve_model("anthropic:claude-opus-4-8", temperature=0.0)
    assert m.thinking == {"type": "adaptive"}                    # adaptive thinking
    assert m.temperature is None                                 # 省 temperature（否则 400）
    assert dict(m.output_config)["effort"] == "high"            # 原生 output_config.effort
    assert m.max_tokens and m.max_tokens >= 16000               # 给足思考+输出容量


def test_anthropic_haiku_keeps_temperature(monkeypatch):
    pytest.importorskip("langchain_anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    m = resolve_model("anthropic:claude-haiku-4-5", temperature=0.0)
    assert m.temperature == 0.0    # 非 adaptive 档 → 仍传 temperature（Haiku 4.5 接受）
    assert not m.thinking          # 无 adaptive thinking


def test_anthropic_effort_override(monkeypatch):
    pytest.importorskip("langchain_anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    m = resolve_model("anthropic:claude-sonnet-5", effort="xhigh")
    assert dict(m.output_config)["effort"] == "xhigh"  # 覆盖目录默认 medium


def test_unknown_anthropic_treated_adaptive(monkeypatch):
    pytest.importorskip("langchain_anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    # 未收录的新 opus → 按名保守当作最前沿 adaptive，防误传 temperature 触 400
    m = resolve_model("anthropic:claude-opus-4-9-future")
    assert m.thinking == {"type": "adaptive"}
    assert m.temperature is None
