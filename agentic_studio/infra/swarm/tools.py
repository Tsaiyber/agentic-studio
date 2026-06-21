"""swarm 工具集（multi-agent.md §2.3-2.4）：让一个 agent 派生子 agent + 互相通信。

`make_swarm_tools(registry, builder, self_id)` 产 LangChain 工具，绑定到「调用方 agent」=self_id。
只在 `execution_mode=autonomous` 的会话注入（guarded/scripted 走确定性 fanout，禁裸 spawn）。
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from langchain_core.tools import tool

from agentic_studio.infra.swarm.registry import AgentRegistry, SpawnDenied, spawn_child


def make_swarm_tools(
    registry: AgentRegistry, builder: Callable[[str], Any], self_id: str
) -> list:
    """绑定到 self_id 的 [spawn_agent, send_message, broadcast, list_agents]。"""

    @tool
    def spawn_agent(scope: str) -> str:
        """派生一个子 agent 去完成 scope 描述的子任务（受深度上限约束）。返回子 agent id。"""
        try:
            cid = spawn_child(registry, self_id, builder=builder, scope=scope)
        except SpawnDenied as e:
            return f"派生被拒：{e}"
        return f"已派生子 agent {cid}（它会在下次安全点收到任务）"

    @tool
    def send_message(to: str, text: str) -> str:
        """给某个 agent（按 id）发私信；它在下次安全点收到，不打断其当前工作。"""
        ok = registry.dm(to, text, source=self_id)
        return "已发送" if ok else f"目标 {to} 不存在或不可达"

    @tool
    def broadcast(text: str) -> str:
        """向本 swarm 其它所有 agent 广播一条消息。"""
        me = registry.get(self_id)
        sid = me.swarm_id if me else self_id
        n = registry.broadcast(sid, text, source=self_id, exclude=(self_id,))
        return f"已广播给 {n} 个 agent"

    @tool
    def list_agents() -> str:
        """列出本 swarm 的 agent（id / 深度 / 状态）。"""
        me = registry.get(self_id)
        sid = me.swarm_id if me else self_id
        rows = [f"{e.session_id}  d{e.depth}  {e.lifecycle}" for e in registry.list(sid)]
        return "\n".join(rows) or "（无）"

    return [spawn_agent, send_message, broadcast, list_agents]
