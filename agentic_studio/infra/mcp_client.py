"""最小同步 MCP stdio 客户端（roadmap D1 live）。

JSON-RPC 2.0 over 子进程 stdin/stdout（换行分隔），按 MCP 规范握手：
`initialize` → `notifications/initialized` → `tools/list` / `tools/call`（协议版本 2025-11-25）。

**为何自带同步客户端**：官方 `langchain-mcp-adapters` 是 async，与本同步引擎（§7 #8）冲突——
async 工具无法在 `.stream()` 里干净运行。最小同步客户端避开该冲突，工具可在同步调用里直调，
零额外依赖（仅 stdlib + 已有 langchain_core）。仅连本地受信任的 stdio MCP server（命令由会话给出）。
"""

from __future__ import annotations

import json
import os
import subprocess
from typing import Any

_PROTOCOL = "2025-11-25"


class McpError(RuntimeError):
    pass


class StdioMcpClient:
    """连一个 stdio MCP server 子进程并同步收发 JSON-RPC。"""

    def __init__(
        self, command: str, args: list[str] | None = None, *, env: dict | None = None
    ) -> None:
        # 强制子进程走 UTF-8：Windows 上 Python 子进程 stdout 默认按 locale（cp936/GBK）编码，
        # 会让父侧 UTF-8 解码在中文 MCP server 上炸 UnicodeDecodeError。PYTHONUTF8/IOENCODING 对
        # 非 Python server 无害。父侧再加 errors="replace" 兜底（坏字节降级而非崩会话）。
        child_env = dict(env) if env is not None else dict(os.environ)
        child_env.setdefault("PYTHONUTF8", "1")
        child_env.setdefault("PYTHONIOENCODING", "utf-8")
        self._proc = subprocess.Popen(  # noqa: S603 —— 命令由会话显式给出（受信任）
            [command, *(args or [])],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace", env=child_env, bufsize=1,
        )
        self._id = 0
        self._handshake()

    def _write(self, msg: dict) -> None:
        assert self._proc.stdin is not None
        self._proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
        self._proc.stdin.flush()

    def _read_until(self, want_id: int) -> dict:
        assert self._proc.stdout is not None
        while True:
            line = self._proc.stdout.readline()
            if not line:
                raise McpError("MCP server 关闭了 stdout（无响应）")
            line = line.strip()
            if not line:
                continue
            msg = json.loads(line)
            if msg.get("id") == want_id:  # 跳过通知/server 发起的其它 id
                return msg

    def _request(self, method: str, params: dict | None = None) -> Any:
        self._id += 1
        rid = self._id
        self._write({"jsonrpc": "2.0", "id": rid, "method": method,
                     **({"params": params} if params is not None else {})})
        resp = self._read_until(rid)
        if "error" in resp:
            raise McpError(f"{method} 失败：{resp['error']}")
        return resp.get("result", {})

    def _notify(self, method: str, params: dict | None = None) -> None:
        self._write({"jsonrpc": "2.0", "method": method,
                     **({"params": params} if params is not None else {})})

    def _handshake(self) -> None:
        from agentic_studio import __version__  # 跟包版本走，别再手抄一份会漂的字面量

        self._request("initialize", {
            "protocolVersion": _PROTOCOL, "capabilities": {},
            "clientInfo": {"name": "agentic-studio", "version": __version__},
        })
        self._notify("notifications/initialized")

    def list_tools(self) -> list[dict]:
        """server 提供的工具规格列表（name / description / inputSchema）。"""
        return self._request("tools/list").get("tools", [])

    def call_tool(self, name: str, arguments: dict | None = None) -> str:
        """调一个工具，返回其 text 内容块拼接（最小客户端只取 type=text）。"""
        res = self._request("tools/call", {"name": name, "arguments": arguments or {}})
        return "".join(
            b.get("text", "") for b in res.get("content", []) if b.get("type") == "text"
        )

    def close(self) -> None:
        try:
            if self._proc.stdin is not None:
                self._proc.stdin.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            self._proc.terminate()
            self._proc.wait(timeout=5)
        except Exception:  # noqa: BLE001
            pass


def _args_model(name: str, input_schema: dict | None) -> Any:
    """把 MCP 工具的 inputSchema（JSON Schema）转成 pydantic 模型，供 langchain 工具校验参数。"""
    from pydantic import create_model

    props = (input_schema or {}).get("properties") or {}
    required = set((input_schema or {}).get("required") or [])
    typemap: dict[str, Any] = {
        "string": str, "integer": int, "number": float,
        "boolean": bool, "array": list, "object": dict,
    }
    fields: dict[str, Any] = {}
    for key, spec in props.items():
        py = typemap.get(spec.get("type"), Any) if isinstance(spec, dict) else Any
        fields[key] = (py, ... if key in required else None)
    return create_model(f"{name}_Args", **fields)


def mcp_stdio_tools(
    command: str, args: list[str] | None = None, *, env: dict | None = None
) -> tuple[list, Any]:
    """连一个 stdio MCP server，把其工具包装成同步 langchain 工具。返回 (tools, closer)。

    closer 关闭子进程——调用方（如 mcp_adapter 的工厂）登记进会话 closers。
    """
    from langchain_core.tools import StructuredTool

    client = StdioMcpClient(command, args, env=env)
    tools: list = []
    for spec in client.list_tools():
        tname = spec["name"]

        def _call(_name: str = tname, **kwargs: Any) -> str:
            return client.call_tool(_name, kwargs)

        tools.append(StructuredTool.from_function(
            func=_call, name=tname, description=spec.get("description", ""),
            args_schema=_args_model(tname, spec.get("inputSchema")),
        ))
    return tools, client.close
