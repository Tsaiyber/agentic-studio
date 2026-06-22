"""MCP capability adapter（infra/mcp_adapter.py）—— 确定性单测，fake tools_provider，无 server。"""

from agentic_studio.core.unit import UnitKind, UnitRegistry
from agentic_studio.infra.mcp_adapter import mcp_capability, register_mcp_capability


def test_mcp_capability_factory_convention():
    manifest, factory = mcp_capability(
        "ext-search", lambda: ["tool_a", "tool_b"], description="外部搜索"
    )
    assert manifest.kind is UnitKind.CAPABILITY and manifest.name == "ext-search"
    # factory 遵循 build_capability_tools 的工厂约定（5 参 + full_body）
    assert factory("sk", "ws", "model", [], full_body=False) == ["tool_a", "tool_b"]


def test_register_mcp_capability_into_registry():
    reg = UnitRegistry()
    register_mcp_capability(reg, "ext", lambda: ["t1"], description="d")
    e = reg.get("ext")
    assert e.manifest.kind is UnitKind.CAPABILITY and e.origin == "mcp"
    # 注册后工厂可被装配层（build_capability_tools）以同一约定调用
    assert e.factory("sk", "ws", "m", [], full_body=True) == ["t1"]
    # 与自写能力同表，可被 resolve_units 解析（mount=可见，platform §4/§5）
    assert "ext" in reg
