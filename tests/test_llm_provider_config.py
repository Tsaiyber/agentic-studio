"""provider-aware 模型装配（infra/llm.py）—— adaptive thinking + effort、no-temperature。"""

import pytest

from agentic_studio.infra.llm import resolve_model


def test_openai_returns_spec_str():
    # 非 deepseek/anthropic → 返回 str，交给 init_chat_model
    assert resolve_model("openai:gpt-4o") == "openai:gpt-4o"


def test_deepseek_builds_chatopenai_with_temperature(monkeypatch):
    pytest.importorskip("langchain_openai")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "x")
    m = resolve_model("deepseek:deepseek-chat", temperature=0.0)
    assert m.__class__.__name__ == "ChatOpenAI"
    assert m.temperature == 0.0  # deepseek 接受并需要 temperature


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
