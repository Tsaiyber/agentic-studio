"""worktree-per-scope 隔离（infra/swarm/worktree.py）—— 用真临时 git repo 的确定性单测。"""

import subprocess
from pathlib import Path

import pytest

from agentic_studio.infra.swarm import WorktreeError, WorktreeManager


def _run(cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True)


def _init_repo(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    _run(path, "init", "-b", "main")
    _run(path, "config", "user.email", "t@t.t")
    _run(path, "config", "user.name", "t")
    (path / "README.md").write_text("base\n", encoding="utf-8")
    _run(path, "add", "-A")
    _run(path, "commit", "-m", "init")


def test_create_commit_integrate(tmp_path):
    repo = tmp_path / "repo"
    _init_repo(repo)
    wt_root = tmp_path / "worktrees"
    wt_root.mkdir()
    m = WorktreeManager(str(repo))

    path = Path(m.create("s1", root=str(wt_root)))
    assert path.is_dir() and "s1" in m.list()

    (path / "feature.txt").write_text("hello from s1\n", encoding="utf-8")
    assert m.commit_all("s1", "add feature") is True
    assert m.commit_all("s1", "noop") is False  # 无改动不空提交

    m.integrate("s1")  # merge swarm/s1 → main
    assert (repo / "feature.txt").exists()  # 文件已集成进基线
    assert (repo / "feature.txt").read_text(encoding="utf-8").strip() == "hello from s1"

    m.remove("s1", delete_branch=True)
    assert "s1" not in m.list()


def test_unknown_worktree(tmp_path):
    repo = tmp_path / "repo"
    _init_repo(repo)
    with pytest.raises(WorktreeError):
        WorktreeManager(str(repo)).integrate("nope")
