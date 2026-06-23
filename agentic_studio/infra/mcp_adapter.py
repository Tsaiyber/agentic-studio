"""MCP-backed capability adapter（roadmap D1）：把外部 MCP server 的工具包装成 UnitManifest
capability，挂进同一 `UnitRegistry`——于是 `build()` 能像挂自写能力一样挂 MCP 生态工具。

两层解耦：
- **适配层（本文件，已建+测）**：`mcp_capability` / `register_mcp_capability`——把一个 tools_provider
  （`() -> list[langchain tools]`）包装成符合 `build_capability_tools` 工厂约定的 capability。
- **live client 层（target）**：连真实 MCP server 取工具（langchain-mcp-adapters，async→sync 桥）
  作为 tools_provider 注入。需可选依赖 + server 验证，故与适配层解耦、可 fake 测。

为何这样切：MCP 客户端是 async，本引擎是 sync（见 engineering §7 同步引擎债），桥接是独立工作；
把"如何取到 MCP 工具"与"如何把工具挂成能力"解耦，后者现在就能做实并测。
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from agentic_studio.core.unit import UnitKind, UnitManifest, UnitRegistry


def mcp_capability(
    name: str,
    tools_provider: Callable[[], list[Any]],
    *,
    description: str = "",
    routing: str | None = None,
) -> tuple[UnitManifest, Callable[..., list[Any]]]:
    """把一组 MCP 工具包装成 capability：返回 (manifest, factory)。

    `tools_provider()` 在装配时被调用，返回该 MCP server 的 langchain 工具（live client 或 fake）。
    factory 签名遵循 `build_capability_tools` 的工厂约定（5 参 + full_body）。
    """
    manifest = UnitManifest(
        name=name, kind=UnitKind.CAPABILITY,
        description=description or f"MCP 能力 {name}", routing=routing,
    )

    def factory(skills_root, workspace, model_spec, closers, *, full_body=True):  # noqa: ANN001
        return list(tools_provider())

    return manifest, factory


def register_mcp_capability(
    registry: UnitRegistry,
    name: str,
    tools_provider: Callable[[], list[Any]],
    *,
    description: str = "",
    routing: str | None = None,
    override: bool = False,
) -> UnitManifest:
    """把 MCP 能力注册进 UnitRegistry（origin='mcp'），返回其 manifest。挂载后 build() 即可解析。"""
    manifest, factory = mcp_capability(
        name, tools_provider, description=description, routing=routing
    )
    registry.register(manifest, factory, origin="mcp", override=override)
    return manifest


def mcp_stdio_capability(
    name: str,
    command: str,
    args: list[str] | None = None,
    *,
    description: str = "",
    env: dict | None = None,
) -> tuple[UnitManifest, Callable[..., list[Any]]]:
    """把一个 **stdio MCP server** 包装成 capability：装配时连接、取工具，关闭器登记进会话 closers。

    用最小同步 MCP 客户端（`infra/mcp_client`），避开官方 async 客户端与同步引擎的冲突（§7 #8）。
    """
    manifest = UnitManifest(
        name=name, kind=UnitKind.CAPABILITY,
        description=description or f"MCP(stdio) 能力 {name}",
    )

    def factory(skills_root, workspace, model_spec, closers, *, full_body=True):  # noqa: ANN001
        from agentic_studio.infra.mcp_client import mcp_stdio_tools

        tools, closer = mcp_stdio_tools(command, args, env=env)
        closers.append(closer)  # 子进程关闭随会话 close
        return tools

    return manifest, factory


def register_mcp_stdio(
    registry: UnitRegistry,
    name: str,
    command: str,
    args: list[str] | None = None,
    *,
    description: str = "",
    env: dict | None = None,
    override: bool = False,
) -> UnitManifest:
    """注册一个 stdio MCP server 为 capability（origin='mcp'）；build() 即可挂载、关闭随会话。"""
    manifest, factory = mcp_stdio_capability(name, command, args, description=description, env=env)
    registry.register(manifest, factory, origin="mcp", override=override)
    return manifest
