"""资源来源解析（动态资源 / 热加载）：把一个「来源串」解析成 `apply_resource_delta` 的增量。

支持的资源/地址类型（用户语义：文件夹 / 文件 / 数据库 / 地址）：
- 本地**文件夹/文件** → 只读挂为 `/loaded/<name>`
- **http(s) URL**（网页/远程文件）→ 拉取进 `workspace/loaded/<name>`（只读文件）
- **git 仓库**（`*.git` / `git@…`）→ clone 进 `workspace/loaded/<name>`（只读目录）
- **postgres DSN** → 挂为 `/db/<alias>`

I/O（fetch / clone）可注入，便于无网络单测。远程 FS（S3/SSH 整体挂载）需 Mirage remote resource，
更重，待接（见 roadmap）。返回的 dict 直接喂 `build.apply_resource_delta(**delta)`。
"""

from __future__ import annotations

import re
import subprocess
import urllib.request
from collections.abc import Callable
from pathlib import Path

_NAME = re.compile(r"[^0-9A-Za-z_.一-鿿-]+")


def classify_source(source: str) -> str:
    """来源串 → 类型：'db' | 'git' | 'url' | 'path'。"""
    s = source.strip()
    if s.startswith(("postgres://", "postgresql://")):
        return "db"
    if s.endswith(".git") or s.startswith("git@"):
        return "git"
    if s.startswith(("http://", "https://")):
        return "url"
    return "path"


def _slug(source: str) -> str:
    base = Path(source.rstrip("/")).name or source
    return _NAME.sub("_", base).strip("_") or "res"


def _default_fetch(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=30) as r:  # noqa: S310 —— 仅 http(s)，来源由用户/agent 显式给出
        return r.read()


def _default_clone(url: str, dest: str) -> None:
    subprocess.run(  # noqa: S603 —— git 命令固定、url 由用户显式给出（受信任本地工具）
        ["git", "clone", "--depth", "1", url, dest],  # noqa: S607
        check=True, capture_output=True,
    )


def prepare_source(
    source: str,
    *,
    workspace_root: str,
    name: str | None = None,
    alias: str | None = None,
    fetch: Callable[[str], bytes] | None = None,
    clone: Callable[[str, str], None] | None = None,
) -> dict:
    """来源串 → `apply_resource_delta` 增量 kwargs（`add_mounts` 或 `add_db`）。

    url/git 会把内容拉取到 `workspace/loaded/<name>` 再挂载（只读）。name 缺省由来源末段派生。
    """
    kind = classify_source(source)
    if kind == "db":
        return {"add_db": [(alias or name or _slug(source), source.strip())]}

    nm = name or _slug(source)
    prefix = f"/loaded/{nm}"
    if kind == "path":
        p = Path(source).expanduser()
        if not p.exists():
            raise ValueError(f"路径不存在：{source}")
        return {"add_mounts": {prefix: str(p.resolve())}}

    loaded = Path(workspace_root) / "loaded"
    loaded.mkdir(parents=True, exist_ok=True)
    dest = loaded / nm
    if kind == "url":
        dest.write_bytes((fetch or _default_fetch)(source))
    else:  # git
        (clone or _default_clone)(source, str(dest))
    return {"add_mounts": {prefix: str(dest)}}
