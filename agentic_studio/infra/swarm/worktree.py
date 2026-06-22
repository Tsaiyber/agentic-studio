"""git worktree-per-scope 隔离（multi-agent.md §2.6）。

并行写**同一 git repo**时，每个 scope 一个 worktree（独立分支 `swarm/<scope>`），互不踩；
worktree manager 负责把分支 merge 回基线（集成）。其余情况各 session 自有 workspace 目录即隔离，
无需 worktree。纯 git 子进程，无第三方依赖。
"""

from __future__ import annotations

import subprocess
from pathlib import Path


class WorktreeError(Exception):
    """git worktree 操作失败。"""


def _git(repo: str, *args: str) -> str:
    r = subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8"
    )
    if r.returncode != 0:
        raise WorktreeError((r.stderr or r.stdout).strip() or f"git {' '.join(args)} 失败")
    return (r.stdout or "").strip()


class WorktreeManager:
    """某个 git repo 上的 worktree 群：每 scope 一个隔离 worktree + 分支，按需集成。"""

    def __init__(
        self, repo: str, *, base_branch: str = "HEAD", branch_prefix: str = "swarm/"
    ) -> None:
        self.repo = str(Path(repo).resolve())
        self.base_branch = base_branch
        self.branch_prefix = branch_prefix
        self._worktrees: dict[str, dict] = {}  # scope_id -> {path, branch}

    def create(self, scope_id: str, *, root: str) -> str:
        """为 scope 建 worktree（新分支 `<prefix><scope_id>`，从 base 分叉）。返回路径。"""
        branch = f"{self.branch_prefix}{scope_id}"
        path = str(Path(root).resolve() / scope_id)
        _git(self.repo, "worktree", "add", "-b", branch, path, self.base_branch)
        self._worktrees[scope_id] = {"path": path, "branch": branch}
        return path

    def commit_all(self, scope_id: str, message: str) -> bool:
        """把 scope 的 worktree 里全部改动 stage+commit。无改动则返回 False（不空提交）。"""
        wt = self._require(scope_id)
        _git(wt["path"], "add", "-A")
        status = _git(wt["path"], "status", "--porcelain")
        if not status:
            return False
        _git(wt["path"], "commit", "-m", message)
        return True

    def integrate(self, scope_id: str) -> None:
        """把 scope 分支 merge 回 repo 当前分支（集成）。"""
        wt = self._require(scope_id)
        _git(self.repo, "merge", "--no-ff", wt["branch"], "-m", f"integrate {scope_id}")

    def remove(self, scope_id: str, *, delete_branch: bool = False) -> None:
        """移除 worktree（可选删分支）。best-effort。"""
        wt = self._worktrees.pop(scope_id, None)
        if not wt:
            return
        try:
            _git(self.repo, "worktree", "remove", "--force", wt["path"])
        except WorktreeError:
            pass
        if delete_branch:
            try:
                _git(self.repo, "branch", "-D", wt["branch"])
            except WorktreeError:
                pass

    def list(self) -> list[str]:
        return list(self._worktrees)

    def _require(self, scope_id: str) -> dict:
        wt = self._worktrees.get(scope_id)
        if wt is None:
            raise WorktreeError(f"未知 worktree {scope_id}")
        return wt
