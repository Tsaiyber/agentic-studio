"""server/ —— 本地引擎 API（Tauri/Rust 壳 ↔ Python 引擎的边界）。

入口层（与 cli/ 同级）：把 `session/build` 装配出的 `SessionEngine` 经 REST + WebSocket
暴露给桌面前端。只在此层引入 fastapi（`desktop` extra）；deepagents 仍只经 `session/build`
间接出现，不破坏 infra 隔离纪律（architecture.md §12）。
"""

from agentic_studio.server.app import create_app

__all__ = ["create_app"]
