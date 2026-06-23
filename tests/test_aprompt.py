"""DeepAgentsSession.aprompt —— 同步引擎→async 的工作线程桥（#8 绕行收敛）。

确定性单测：用 stub 借调 aprompt 方法（只用 self.prompt + self._sid），不建真引擎、无 LLM。
"""

import asyncio

import pytest

pytest.importorskip("deepagents")  # 引擎模块在顶层 import deepagents/mirage

from agentic_studio.infra.deepagents_engine import DeepAgentsSession  # noqa: E402
from agentic_studio.infra.session import SessionEvent  # noqa: E402


class _Stub:
    _sid = "t"

    def prompt(self, message):
        yield SessionEvent(type="text_delta", text=f"hi:{message}")
        yield SessionEvent(type="agent_end")


class _Boom:
    _sid = "t"

    def prompt(self, message):
        raise RuntimeError("boom")
        yield  # 不可达：让 prompt 成为生成器


def _drain(stub, msg):
    async def run():
        return [ev async for ev in DeepAgentsSession.aprompt(stub, msg)]
    return asyncio.run(run())


def test_aprompt_bridges_events_in_order():
    evs = _drain(_Stub(), "x")
    assert [e.type for e in evs] == ["text_delta", "agent_end"]
    assert evs[0].text == "hi:x"


def test_aprompt_turns_worker_exception_into_error_event():
    evs = _drain(_Boom(), "x")
    assert [e.type for e in evs] == ["error"]
    assert "boom" in evs[0].text
