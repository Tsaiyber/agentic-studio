"""swarm 运行期（infra/swarm）—— 确定性单测，不需 LLM。"""

import pytest

from agentic_studio.infra.soft_interrupt import Inbox
from agentic_studio.infra.swarm import (
    AgentRegistry,
    SpawnDenied,
    make_swarm_tools,
    spawn_child,
)


class FakeAgent:
    """鸭子类型 handle：只需 post_message（= DeepAgentsSession 那部分）。"""

    def __init__(self) -> None:
        self.inbox = Inbox()

    def post_message(self, text: str, *, urgent: bool = False, source: str = "") -> None:
        self.inbox.post(text, urgent=urgent, source=source)


def test_register_inherits_depth_swarm_parent():
    reg = AgentRegistry()
    reg.register("root", handle=FakeAgent(), swarm_id="root")
    child = reg.register("child", handle=FakeAgent(), parent_id="root")
    assert child.depth == 1
    assert child.parent_id == "root"
    assert child.swarm_id == "root"  # 从父继承


def test_subtree():
    reg = AgentRegistry()
    reg.register("r", handle=FakeAgent(), swarm_id="r")
    reg.register("a", handle=FakeAgent(), parent_id="r")
    reg.register("b", handle=FakeAgent(), parent_id="a")
    assert set(reg.subtree("r")) == {"r", "a", "b"}
    assert set(reg.subtree("a")) == {"a", "b"}


def test_spawn_child_and_depth_cap():
    reg = AgentRegistry(max_depth=1)
    reg.register("r", handle=FakeAgent(), swarm_id="r")
    built: dict = {}

    def builder(cid: str):
        a = FakeAgent()
        built[cid] = a
        return a

    c0 = spawn_child(reg, "r", builder=builder, scope="do X")
    assert c0 == "r-c0"
    e = reg.get("r-c0")
    assert e.depth == 1 and e.parent_id == "r" and e.swarm_id == "r"
    assert built["r-c0"].inbox.drain()[0]["text"] == "do X"  # scope 注入子 inbox

    with pytest.raises(SpawnDenied):  # 深度封顶（max_depth=1，child 已在 depth 1）
        spawn_child(reg, "r-c0", builder=builder, scope="deeper")


def test_dm_and_broadcast():
    reg = AgentRegistry()
    a, b = FakeAgent(), FakeAgent()
    reg.register("a", handle=a, swarm_id="s")
    reg.register("b", handle=b, swarm_id="s")
    assert reg.dm("b", "hi", source="a") is True
    assert b.inbox.drain()[0]["text"] == "hi"
    assert reg.dm("nope", "x") is False  # 不存在

    n = reg.broadcast("s", "all", source="a", exclude=("a",))
    assert n == 1
    assert b.inbox.pending() is True
    assert a.inbox.pending() is False  # 被 exclude


def test_swarm_tools():
    reg = AgentRegistry()
    reg.register("self", handle=FakeAgent(), swarm_id="self")

    def builder(cid: str):
        return FakeAgent()

    tools = make_swarm_tools(reg, builder, "self")
    assert {t.name for t in tools} == {"spawn_agent", "send_message", "broadcast", "list_agents"}
    spawn = next(t for t in tools if t.name == "spawn_agent")
    res = spawn.invoke({"scope": "task1"})
    assert "self-c0" in res
    assert reg.get("self-c0") is not None
