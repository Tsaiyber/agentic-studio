"""同步 MCP stdio 客户端（infra/mcp_client.py）—— 对真实 in-repo stdio server 跑协议 e2e。"""

import sys
from pathlib import Path

_SERVER = str(Path(__file__).parent / "_mcp_echo_server.py")


def test_stdio_client_handshake_list_call():
    from agentic_studio.infra.mcp_client import StdioMcpClient

    c = StdioMcpClient(sys.executable, [_SERVER])
    try:
        assert [t["name"] for t in c.list_tools()] == ["echo"]   # 握手 + tools/list
        assert c.call_tool("echo", {"text": "你好"}) == "你好"     # tools/call 取 text 内容
    finally:
        c.close()


def test_mcp_stdio_tools_wraps_as_langchain():
    import pytest
    pytest.importorskip("langchain_core")
    from agentic_studio.infra.mcp_client import mcp_stdio_tools

    tools, closer = mcp_stdio_tools(sys.executable, [_SERVER])
    try:
        echo = next((t for t in tools if getattr(t, "name", "") == "echo"), None)
        assert echo is not None
        assert "text" in echo.args                                # inputSchema → 参数 schema
    finally:
        closer()


def test_register_mcp_stdio_into_registry():
    import pytest
    pytest.importorskip("langchain_core")
    from agentic_studio.core.unit import UnitKind, UnitRegistry
    from agentic_studio.infra.mcp_adapter import register_mcp_stdio

    reg = UnitRegistry()
    register_mcp_stdio(reg, "ext-echo", sys.executable, [_SERVER])
    e = reg.get("ext-echo")
    assert e.manifest.kind is UnitKind.CAPABILITY and e.origin == "mcp"
    closers: list = []
    tools = e.factory("sk", "ws", "m", closers, full_body=True)   # 工厂连接 MCP、登记关闭器
    try:
        assert any(getattr(t, "name", "") == "echo" for t in tools)
        assert len(closers) == 1
    finally:
        for c in closers:
            c()
