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


_AT = re.compile(r"@(\S+)")


def extract_sources(message: str) -> list[str]:
    """从消息抽出 `@<来源>` 形式的资源引用——仅取像路径/URL/DSN/git 的；裸词 `@name`（plugin）不取。

    用于 `@` 入口：送 turn 前据此 reconfigure（该资源本回合即可见）。
    """
    out: list[str] = []
    for tok in _AT.findall(message or ""):
        t = tok.rstrip(".,;:!?。，；：！？）)】」、")  # 去尾随标点（含中文）
        looks_source = (
            "/" in t or "\\" in t or t.endswith(".git")
            or t.startswith(("http://", "https://", "postgres://", "postgresql://", "git@"))
        )
        if looks_source and t not in out:
            out.append(t)
    return out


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


# ── agent mount 入口：工具排队 + 回合间排空（引擎须在回合之间重建，不能回合中途热重配）──


def make_resource_tools(pending: list) -> list:
    """`mount_resource` / `unmount_resource` 工具：把请求排进 `pending`（list），由 harness 在
    **回合之间**排空应用（`drain_pending` → `reconfigure_session`）。返回 langchain 工具列表。"""
    from langchain_core.tools import tool

    @tool
    def mount_resource(source: str, name: str = "") -> str:
        """挂载一个资源到工作区：本地文件夹/文件路径、http(s) URL、git 仓库、或 postgres DSN。
        **本回合结束后生效**，下一回合即可在 /loaded/<name>（或 /db/<alias>）访问。"""
        pending.append({"op": "mount", "source": source, "name": name or None})
        return f"已排队挂载 {source}（本回合结束后生效、下回合可见）"

    @tool
    def unmount_resource(prefix: str) -> str:
        """卸载先前挂载的资源；prefix 如 /loaded/<name> 或 /db/<alias>。本回合结束后生效。"""
        pending.append({"op": "unmount", "prefix": prefix})
        return f"已排队卸载 {prefix}（本回合结束后生效）"

    return [mount_resource, unmount_resource]


def drain_pending(
    pending: list,
    *,
    workspace_root: str,
    fetch: Callable[[str], bytes] | None = None,
    clone: Callable[[str, str], None] | None = None,
) -> dict:
    """把排队的资源请求合并成一个 `apply_resource_delta` 增量 kwargs，并清空 pending（空 → {}）。

    调用方：`delta = drain_pending(...)`；非空则 `reconfigure_session(spec, **delta)`。
    不在此 import session（避免 infra→session 反依赖）；apply 由调用方做。
    """
    if not pending:
        return {}
    add_mounts: dict[str, str] = {}
    remove_mounts: list[str] = []
    add_db: list[tuple[str, str]] = []
    remove_db: list[str] = []
    for req in pending:
        if req.get("op") == "mount":
            d = prepare_source(req["source"], workspace_root=workspace_root,
                               name=req.get("name"), fetch=fetch, clone=clone)
            add_mounts.update(d.get("add_mounts", {}))
            add_db += d.get("add_db", [])
        else:  # unmount
            pfx = req["prefix"]
            if pfx.startswith("/db/"):
                remove_db.append(pfx[len("/db/"):])
            else:
                remove_mounts.append(pfx)
    pending.clear()
    return {"add_mounts": add_mounts, "remove_mounts": remove_mounts,
            "add_db": add_db, "remove_db": remove_db}
