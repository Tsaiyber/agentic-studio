"""swarm 注册表 + 通信（infra/swarm/registry.py）—— 确定性单测，不需 LLM。"""

from agentic_studio.infra.soft_interrupt import Inbox
from agentic_studio.infra.swarm import AgentRegistry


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


def test_can_spawn_depth_cap():
    reg = AgentRegistry(max_depth=1)
    reg.register("r", handle=FakeAgent(), swarm_id="r")  # depth 0
    assert reg.can_spawn("r") is True  # 0 < 1
    reg.register("r-c0", handle=FakeAgent(), parent_id="r")  # depth 1
    assert reg.can_spawn("r-c0") is False  # 1 < 1 不成立 → 封顶
    assert reg.can_spawn("unknown") is True  # 未登记 root 视作 depth 0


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
