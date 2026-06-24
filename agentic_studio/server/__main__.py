"""`python -m agentic_studio.server` —— 起引擎 API（也是 PyInstaller 打包入口）。

配置走 env，便于桌面壳 / 打包后无参启动：
  AS_HOST(127.0.0.1) / AS_PORT(8765) / AS_MODEL(deepseek:deepseek-chat) /
  AS_WORKSPACE_ROOT(./.workspaces) / AS_SKILLS_DIR(<包内>/skills)
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def _skills_dir() -> str:
    if d := os.environ.get("AS_SKILLS_DIR"):
        return d
    # 冻结（PyInstaller）时资源在 sys._MEIPASS；否则在源码树。
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    cand = base / "agentic_studio" / "skills"
    return str(cand if cand.is_dir() else Path(__file__).resolve().parents[1] / "skills")


def main() -> None:
    import uvicorn
    from dotenv import load_dotenv

    from agentic_studio.server.app import create_app

    load_dotenv()
    root = os.environ.get("AS_WORKSPACE_ROOT") or str(Path.cwd() / ".workspaces")
    app = create_app(
        base_dir=root,
        skills_root=_skills_dir(),
        default_model=os.environ.get("AS_MODEL", "deepseek:deepseek-chat"),
    )
    uvicorn.run(
        app,
        host=os.environ.get("AS_HOST", "127.0.0.1"),
        port=int(os.environ.get("AS_PORT", "8765")),
        log_level="warning",
        http="h11",  # 纯 Python HTTP 解析，绕开 httptools 原生扩展（见 cli.serve 注释）
    )


if __name__ == "__main__":
    main()
