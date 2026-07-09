"""Anthropic prompt caching 中间件 —— 确定性单测，无网络。

要点：断点只打在 system 末尾（缓存 tools+system 稳定前缀）、幂等、仅 Anthropic 生效。
"""

from langchain_core.messages import SystemMessage

from agentic_studio.infra.prompt_cache import (
    AnthropicPromptCache,
    apply_cache_breakpoint,
    is_anthropic,
)


class _Model:
    def __init__(self, llm_type: str) -> None:
        self._llm_type = llm_type


class _Req:
    """轻量 fake ModelRequest（只用到 model / system_message / override）。"""

    def __init__(self, model, system_message) -> None:  # noqa: ANN001
        self.model = model
        self.system_message = system_message

    def override(self, **kw):  # noqa: ANN003, ANN201
        r = _Req(self.model, self.system_message)
        for k, v in kw.items():
            setattr(r, k, v)
        return r


# ── provider 判别 ──


def test_is_anthropic_by_llm_type():
    assert is_anthropic(_Model("anthropic-chat")) is True
    assert is_anthropic(_Model("openai-chat")) is False   # DeepSeek 走 ChatOpenAI
    assert is_anthropic(object()) is False


# ── 断点落点 ──


def test_str_system_becomes_block_with_breakpoint():
    out = apply_cache_breakpoint(SystemMessage(content="你是 agent"))
    assert out is not None
    assert out.content == [
        {"type": "text", "text": "你是 agent", "cache_control": {"type": "ephemeral"}}
    ]


def test_breakpoint_goes_on_last_block_only():
    sm = SystemMessage(content=[
        {"type": "text", "text": "A"},
        {"type": "text", "text": "B"},
    ])
    out = apply_cache_breakpoint(sm)
    assert out is not None
    assert "cache_control" not in out.content[0]
    assert out.content[1]["cache_control"] == {"type": "ephemeral"}


def test_idempotent_when_breakpoint_exists():
    """已有断点不再叠（Anthropic 最多 4 个）。"""
    sm = SystemMessage(content=[
        {"type": "text", "text": "A", "cache_control": {"type": "ephemeral"}}
    ])
    assert apply_cache_breakpoint(sm) is None


def test_empty_or_missing_system_is_noop():
    assert apply_cache_breakpoint(None) is None
    assert apply_cache_breakpoint(SystemMessage(content="   ")) is None
    assert apply_cache_breakpoint(SystemMessage(content=[])) is None


def test_original_system_message_not_mutated():
    sm = SystemMessage(content=[{"type": "text", "text": "A"}])
    apply_cache_breakpoint(sm)
    assert "cache_control" not in sm.content[0]   # 原对象不被就地改写


# ── 中间件行为 ──


def test_middleware_marks_only_for_anthropic():
    mw = AnthropicPromptCache()
    seen: list = []

    req = _Req(_Model("anthropic-chat"), SystemMessage(content="P"))
    mw.wrap_model_call(req, lambda r: seen.append(r.system_message))
    assert seen[0].content[-1]["cache_control"] == {"type": "ephemeral"}


def test_middleware_passthrough_for_non_anthropic():
    mw = AnthropicPromptCache()
    seen: list = []
    sm = SystemMessage(content="P")

    req = _Req(_Model("openai-chat"), sm)
    mw.wrap_model_call(req, lambda r: seen.append(r.system_message))
    assert seen[0] is sm  # 原样透传，未包装成 block


def test_middleware_passthrough_when_no_system():
    mw = AnthropicPromptCache()
    seen: list = []
    req = _Req(_Model("anthropic-chat"), None)
    mw.wrap_model_call(req, lambda r: seen.append(r.system_message))
    assert seen == [None]


# ── 集成：验真接口（上面的 fake request 单测抓不到这两条）──


def test_override_accepts_system_message():
    """回归：`system_message` 必须是 ModelRequest.override 的合法 key（升 langchain 可能改）。"""
    from langchain.agents.middleware.types import _ModelRequestOverrides

    assert "system_message" in _ModelRequestOverrides.__annotations__


def test_cache_control_reaches_real_anthropic_payload(monkeypatch):
    """真 ChatAnthropic 构造的请求体里确实带 cache_control（只建 payload，不发网络）。

    block 形状写错的话，Anthropic 会静默不缓存——单测看不出来，只有查真 payload 才知道。
    """
    import pytest as _pytest

    _pytest.importorskip("langchain_anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy-not-used")
    from langchain_anthropic import ChatAnthropic
    from langchain_core.messages import HumanMessage

    m = ChatAnthropic(model="claude-opus-4-8")
    sm = apply_cache_breakpoint(SystemMessage(content="你是 agent，遵守以下规则…"))
    payload = m._get_request_payload([sm, HumanMessage("hi")])
    assert payload["system"][-1]["cache_control"] == {"type": "ephemeral"}


# ── 思考提取（reasoning_delta 的来源，两种 provider 形态）──


def test_reasoning_extraction_anthropic_and_deepseek():
    from agentic_studio.infra.deepagents_engine import _reasoning_of

    class _M:
        def __init__(self, content="", ak=None) -> None:  # noqa: ANN001
            self.content = content
            self.additional_kwargs = ak or {}

    # Anthropic：content 里的 thinking block
    m = _M(content=[{"type": "thinking", "thinking": "想一想"}, {"type": "text", "text": "答案"}])
    assert _reasoning_of(m) == "想一想"

    # DeepSeek reasoner：additional_kwargs.reasoning_content
    assert _reasoning_of(_M(ak={"reasoning_content": "推理中"})) == "推理中"

    # 纯正文不该被当成思考（否则会重复出两遍）
    assert _reasoning_of(_M(content="只是答案")) == ""
    assert _reasoning_of(_M(content=[{"type": "text", "text": "答案"}])) == ""
