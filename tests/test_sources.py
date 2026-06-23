"""资源来源解析（infra/sources.py）—— 确定性单测，fetch/clone 注入，无网络。"""

import pytest

from agentic_studio.infra.sources import classify_source, prepare_source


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
