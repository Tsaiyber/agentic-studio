"""软中断注入（infra/soft_interrupt.py）—— 确定性单测，不需 LLM。"""

from langchain_core.messages import HumanMessage

from agentic_studio.infra.soft_interrupt import Inbox, SoftInterruptMiddleware


def test_inbox_post_drain_pending():
    ib = Inbox()
    assert ib.pending() is False
    ib.post("hi")
    ib.post("there", source="agentB")
    assert ib.pending() is True
    items = ib.drain()
    assert [i["text"] for i in items] == ["hi", "there"]
    assert items[1]["source"] == "agentB"
    assert ib.pending() is False  # drained
    assert ib.drain() == []


def test_middleware_transparent_when_empty():
    mw = SoftInterruptMiddleware(Inbox())
    assert mw.before_model({"messages": []}, None) is None


def test_middleware_injects_then_drains():
    ib = Inbox()
    mw = SoftInterruptMiddleware(ib)
    ib.post("hello")
    ib.post("world", source="coord")
    out = mw.before_model({"messages": []}, None)
    assert out is not None
    msgs = out["messages"]
    assert len(msgs) == 1 and isinstance(msgs[0], HumanMessage)
    assert "hello" in msgs[0].content
    assert "[coord] world" in msgs[0].content  # 带 source 前缀
    # 注入后队列清空，不重复注入
    assert mw.before_model({"messages": []}, None) is None
