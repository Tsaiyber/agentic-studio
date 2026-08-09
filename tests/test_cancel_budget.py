"""真停止（取消令牌 + 两个安全点 + 断流自动取消）与预算闸 —— 确定性单测，不需 LLM。

回归的是一个真 bug：此前前端 abort 只断 SSE，工作线程仍把整回合跑完（继续烧 token、
继续写工作区、结果仍落 checkpointer）。这里锁住"消费方离场 → 工作线程真停"。
"""

import asyncio
import threading

import pytest

pytest.importorskip("deepagents")  # 引擎模块顶层 import deepagents/mirage

from agentic_studio.infra.deepagents_engine import DeepAgentsSession  # noqa: E402
from agentic_studio.infra.session import SessionEvent  # noqa: E402
from agentic_studio.infra.soft_interrupt import (  # noqa: E402
    CancelToken,
    Inbox,
    RunCancelled,
    SoftInterruptMiddleware,
)

# ── 取消令牌 ──


def test_cancel_token_semantics():
    t = CancelToken()
    assert t.is_cancelled() is False
    t.raise_if_cancelled()  # 未取消 → 不抛
    t.cancel()
    assert t.is_cancelled() is True
    with pytest.raises(RunCancelled):
        t.raise_if_cancelled()
    t.reset()
    assert t.is_cancelled() is False


# ── 安全点 D：模型调用前 ──


def test_before_model_raises_when_cancelled():
    t = CancelToken()
    t.cancel()
    mw = SoftInterruptMiddleware(Inbox(), t)
    with pytest.raises(RunCancelled):
        mw.before_model({"messages": []}, None)


# ── 安全点 C：工具执行前（长工具序列能早停，不必等下次模型调用）──


def test_wrap_tool_call_raises_before_running_tool():
    t = CancelToken()
    t.cancel()
    mw = SoftInterruptMiddleware(Inbox(), t)
    ran: list = []
    with pytest.raises(RunCancelled):
        mw.wrap_tool_call("req", lambda r: ran.append(r))
    assert ran == []  # 工具没被执行


def test_uncancelled_middleware_is_transparent():
    mw = SoftInterruptMiddleware(Inbox(), CancelToken())
    assert mw.before_model({"messages": []}, None) is None
    assert mw.wrap_tool_call("req", lambda r: f"ran:{r}") == "ran:req"


def test_cancel_does_not_break_injection():
    """未取消时注入照常（取消检查不能顺手吃掉 inbox）。"""
    ib = Inbox()
    ib.post("插一句")
    mw = SoftInterruptMiddleware(ib, CancelToken())
    out = mw.before_model({"messages": []}, None)
    assert out is not None and "插一句" in out["messages"][0].content


# ── 断流 → 工作线程真停（核心回归）──


class _Forever:
    """无限产事件，只有取消令牌置位才停。借调 DeepAgentsSession.aprompt。"""

    _sid = "t"

    def __init__(self) -> None:
        self.cancel_token = CancelToken()
        self.stopped = threading.Event()

    def cancel(self) -> None:
        self.cancel_token.cancel()

    def prompt(self, message):  # noqa: ANN001, ANN201
        try:
            while True:
                self.cancel_token.raise_if_cancelled()
                yield SessionEvent(type="text_delta", text=".")
        except RunCancelled:
            yield SessionEvent(type="cancelled")
        finally:
            self.stopped.set()


def test_aprompt_cancels_worker_when_consumer_leaves():
    stub = _Forever()

    async def run() -> None:
        agen = DeepAgentsSession.aprompt(stub, "x")
        async for _ev in agen:
            break  # 消费方提前离场 == SSE 断流 / 客户端 abort
        await agen.aclose()
        # 在事件循环仍活着时等工作线程收尾（避免 call_soon_threadsafe 竞态）
        await asyncio.get_running_loop().run_in_executor(None, stub.stopped.wait, 5.0)

    asyncio.run(run())
    assert stub.cancel_token.is_cancelled() is True
    assert stub.stopped.is_set() is True  # 工作线程真停了，而不是跑完整回合


def test_aprompt_normal_completion_does_not_cancel():
    class _Done:
        _sid = "t"
        cancelled = False

        def cancel(self) -> None:
            self.cancelled = True

        def prompt(self, message):  # noqa: ANN001, ANN201
            yield SessionEvent(type="agent_end")

    stub = _Done()

    async def run() -> list:
        return [ev async for ev in DeepAgentsSession.aprompt(stub, "x")]

    evs = asyncio.run(run())
    assert [e.type for e in evs] == ["agent_end"]
    assert stub.cancelled is False  # 正常跑完不该误触发取消


# ── 集成：取消要能穿透真 LangGraph 图 ──


def test_cancel_propagates_through_real_langgraph(tmp_path, monkeypatch):
    """真引擎 + 真图：运行中取消 → middleware 抛 RunCancelled → prompt() 转成 `cancelled`。

    零 API 调用：取消在**首次模型调用之前**的 before_model 就抛出，故无需真 key、无成本。
    上面那些直接调 middleware 的单测**抓不到**「LangGraph 把异常包了一层」这类回归——这条能。
    """
    monkeypatch.setenv("DEEPSEEK_API_KEY", "dummy-not-used")
    s = DeepAgentsSession(
        session_id="cancel-live",
        workspace_root=str(tmp_path),
        model="deepseek:deepseek-v4-flash",
        tools=[],
        allow_exec=False,
        record_trajectory=False,
    )
    try:
        gen = s.prompt("hi")
        assert next(gen).type == "turn_start"  # 回合已开始（cancel_token 已被 reset）
        s.cancel()  # ← 用户此刻点停止
        assert [e.type for e in gen] == ["cancelled"]  # 不是 error；也没打到模型（否则 401）
        assert s.cancel_token.is_cancelled() is False  # 回合收尾已复位，下回合可正常开始
    finally:
        s.close()


# ── 预算闸：超额拒绝开新回合（事后记账 → 事前 enforcement）──


def test_prompt_refuses_new_turn_when_budget_exhausted():
    class _Broke:
        _recorder = None
        _max_cost_usd = 0.01
        _spent_usd = 0.02
        cancel_token = CancelToken()

    evs = list(DeepAgentsSession.prompt(_Broke(), "hi"))
    assert [e.type for e in evs] == ["error"]
    assert "预算" in evs[0].text


def test_prompt_allows_turn_under_budget():
    """预算未超 → 不在这道闸上拦（后续会去调真引擎，此处只验证没有提前 return）。"""

    class _Ok:
        _recorder = None
        _max_cost_usd = 1.0
        _spent_usd = 0.0
        cancel_token = CancelToken()

    gen = DeepAgentsSession.prompt(_Ok(), "hi")
    first = next(gen)
    assert first.type == "turn_start"  # 放行到 turn_start，而非 error
    gen.close()


# ── 预算闸的 env 配置（装配期单一构造点读取）──


def test_budget_from_env_defaults_and_overrides(monkeypatch):
    from agentic_studio.session.build import _budget_from_env

    monkeypatch.delenv("AS_MAX_STEPS", raising=False)
    monkeypatch.delenv("AS_MAX_COST_USD", raising=False)
    assert _budget_from_env() == (60, None)  # 默认：步数有顶、成本不限

    monkeypatch.setenv("AS_MAX_STEPS", "12")
    monkeypatch.setenv("AS_MAX_COST_USD", "0.5")
    assert _budget_from_env() == (12, 0.5)


def test_budget_bad_env_falls_back_not_silently_disabled(monkeypatch):
    """错拼的 env 不能把闸悄悄拆了。"""
    from agentic_studio.session.build import _budget_from_env

    monkeypatch.setenv("AS_MAX_STEPS", "abc")
    monkeypatch.setenv("AS_MAX_COST_USD", "xyz")
    steps, cost = _budget_from_env()
    assert steps == 60 and cost is None
