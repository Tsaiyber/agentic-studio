"""#7 去风险：并发 StudioBackend 的 workspace 隔离回归测。

调查发现两 backend 同名路径互不串扰（read/write/edit/ls 文件 API 各走各的 workspace）——
swarm/桌面并发的实际隔离担忧在文件工具路径上**不复现**。此测把该保证钉死、防回归。
残留 narrow：原始 `builtins.open('/vfs')`（python-execute 直调）的全局 patch 路由仍在 Mirage 内部。
"""

import pytest

pytest.importorskip("mirage")
pytest.importorskip("deepagents")

from mirage.resource.disk import DiskResource  # noqa: E402
from mirage.types import MountMode  # noqa: E402
from mirage.workspace.workspace import Workspace  # noqa: E402

from agentic_studio.infra.mirage_backend import StudioBackend  # noqa: E402


def _backend(root: str, sid: str) -> StudioBackend:
    ws = Workspace(
        resources={"/": DiskResource(root=root)}, mode=MountMode.EXEC, session_id=sid
    )
    return StudioBackend(ws, session_id=sid, allow_exec=False)


def test_concurrent_backends_do_not_cross_contaminate(tmp_path):
    d1 = tmp_path / "w1"
    d2 = tmp_path / "w2"
    d1.mkdir()
    d2.mkdir()
    b1 = _backend(str(d1), "s1")
    b2 = _backend(str(d2), "s2")
    try:
        b1.write("/note.md", "from-s1")
        b2.write("/note.md", "from-s2")          # 同名路径、不同 backend
        assert "from-s1" in b1.read("/note.md")
        assert "from-s2" in b2.read("/note.md")
        assert "from-s2" not in b1.read("/note.md")   # 无串扰
        assert "from-s1" not in b2.read("/note.md")
    finally:
        b1.shutdown()
        b2.shutdown()
