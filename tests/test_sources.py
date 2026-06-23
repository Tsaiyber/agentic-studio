"""资源来源解析（infra/sources.py）—— 确定性单测，fetch/clone 注入，无网络。"""

import pytest

from agentic_studio.infra.sources import classify_source, prepare_source


def test_extract_sources_picks_source_like_only():
    from agentic_studio.infra.sources import extract_sources
    msg = "看 @/data/refs 和 @cropland，还有 @https://e.com/p 与 @git@h:a/b.git。"
    assert extract_sources(msg) == ["/data/refs", "https://e.com/p", "git@h:a/b.git"]
    assert extract_sources("纯文本，@plugin 裸词不算") == []   # 裸词 = plugin，不取


def test_classify():
    assert classify_source("postgres://u:p@h/db") == "db"
    assert classify_source("https://github.com/a/b.git") == "git"
    assert classify_source("git@github.com:a/b.git") == "git"
    assert classify_source("https://example.com/page") == "url"
    assert classify_source("/home/user/data") == "path"


def test_prepare_db():
    d = prepare_source("postgresql://u:p@h/crop", workspace_root="/ws", alias="crop")
    assert d == {"add_db": [("crop", "postgresql://u:p@h/crop")]}


def test_prepare_local_path(tmp_path):
    folder = tmp_path / "refs"
    folder.mkdir()
    d = prepare_source(str(folder), workspace_root="/ws", name="refs")
    assert d == {"add_mounts": {"/loaded/refs": str(folder.resolve())}}


def test_prepare_path_missing_raises(tmp_path):
    with pytest.raises(ValueError, match="路径不存在"):
        prepare_source(str(tmp_path / "nope"), workspace_root="/ws")


def test_prepare_url_fetches_to_workspace(tmp_path):
    seen = {}

    def _fake_fetch(url):
        seen["url"] = url
        return b"hello-web"

    d = prepare_source("https://example.com/doc.txt", workspace_root=str(tmp_path),
                       name="doc.txt", fetch=_fake_fetch)
    assert d == {"add_mounts": {"/loaded/doc.txt": str(tmp_path / "loaded" / "doc.txt")}}
    assert (tmp_path / "loaded" / "doc.txt").read_bytes() == b"hello-web"
    assert seen["url"] == "https://example.com/doc.txt"


def test_prepare_git_clones_to_workspace(tmp_path):
    cloned = {}

    def _fake_clone(url, dest):
        cloned["url"], cloned["dest"] = url, dest
        Path_dest = __import__("pathlib").Path(dest)
        Path_dest.mkdir(parents=True, exist_ok=True)
        (Path_dest / "README").write_text("x", encoding="utf-8")

    d = prepare_source("https://github.com/a/b.git", workspace_root=str(tmp_path),
                       name="b", clone=_fake_clone)
    assert d == {"add_mounts": {"/loaded/b": str(tmp_path / "loaded" / "b")}}
    assert cloned["url"] == "https://github.com/a/b.git"


def test_resource_tools_queue_requests():
    pytest.importorskip("langchain_core")
    from agentic_studio.infra.sources import make_resource_tools

    pending: list = []
    tools = {t.name: t for t in make_resource_tools(pending)}
    assert set(tools) == {"mount_resource", "unmount_resource"}
    tools["mount_resource"].invoke({"source": "/some/dir", "name": "d"})
    tools["unmount_resource"].invoke({"prefix": "/db/crop"})
    assert pending == [
        {"op": "mount", "source": "/some/dir", "name": "d"},
        {"op": "unmount", "prefix": "/db/crop"},
    ]


def test_drain_pending_merges_and_clears(tmp_path):
    from agentic_studio.infra.sources import drain_pending

    folder = tmp_path / "dir"
    folder.mkdir()
    pending = [
        {"op": "mount", "source": str(folder), "name": "d"},
        {"op": "unmount", "prefix": "/loaded/old"},
        {"op": "unmount", "prefix": "/db/crop"},
    ]
    delta = drain_pending(pending, workspace_root=str(tmp_path))
    assert delta["add_mounts"] == {"/loaded/d": str(folder.resolve())}
    assert delta["remove_mounts"] == ["/loaded/old"]
    assert delta["remove_db"] == ["crop"]        # /db/<alias> → remove_db
    assert pending == []                          # 已清空


def test_drain_pending_empty():
    from agentic_studio.infra.sources import drain_pending
    assert drain_pending([], workspace_root="/ws") == {}
