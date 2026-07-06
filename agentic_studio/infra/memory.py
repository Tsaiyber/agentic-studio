"""分层记忆统一读写接口（roadmap F2 / platform §9）。

把三层记忆收到一个门面后，调用方不必各自拼三套 API：
- 短期：会话线程态（最近对话）—— 经 `history_fn`（如 `SessionEngine.history`）。
- 工作：workspace VFS —— 落盘到 `workspace/memory/<key>.md`，会话内可读写（workspace-as-state）。
- 长期：语义索引 —— 经 `searcher.semantic(query, k)`（可选；跨会话持久索引仍为 target）。

纯标准库 + 可选注入（history_fn / searcher），不绑 deepagents，可用 fake 单测。
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

_SAFE = re.compile(r"[^0-9A-Za-z_一-鿿-]+")


class Memory:
    """一个工作区的分层记忆门面（读写都经此）。"""

    def __init__(
        self,
        workspace_root: str,
        *,
        history_fn: Callable[[], list[dict]] | None = None,
        searcher: Any = None,
    ) -> None:
        self._dir = Path(workspace_root) / "memory"
        self._history_fn = history_fn
        self._searcher = searcher

    # ── 工作记忆（VFS，可读写）──
    def note(self, key: str, text: str) -> str:
        """写一条工作记忆到 workspace/memory/<key>.md，返回落盘路径。"""
        self._dir.mkdir(parents=True, exist_ok=True)
        p = self._dir / f"{_SAFE.sub('_', key).strip('_') or 'note'}.md"
        p.write_text(text, encoding="utf-8")
        return str(p)

    def read(self, key: str) -> str | None:
        p = self._dir / f"{_SAFE.sub('_', key).strip('_') or 'note'}.md"
        return p.read_text(encoding="utf-8") if p.is_file() else None

    def notes(self) -> list[str]:
        """列出已存工作记忆的 key（按名排序）。"""
        if not self._dir.is_dir():
            return []
        return sorted(p.stem for p in self._dir.glob("*.md"))

    def search(self, query: str, k: int = 5) -> list[tuple[str, str]]:
        """长期召回：对已存 notes 按关键词相关度检索（自足，无需外部索引）。返回 [(key, 片段)]。

        中英混合：整串子串命中权重高 + 分词（CJK 连块作一 term）词频叠加。分层记忆的「长期」层
        用积累的 notes 本身当可检索记忆库——不确定 key 时按内容找回。
        """
        q = query.strip().lower()
        if not q:
            return []
        terms = [t for t in re.split(r"[^0-9a-z一-鿿]+", q) if t]
        scored: list[tuple[int, str, str]] = []
        for key in self.notes():
            text = self.read(key) or ""
            low = text.lower()
            score = low.count(q) * 3 + sum(low.count(t) for t in terms)
            if score:
                scored.append((score, key, text))
        scored.sort(key=lambda x: (-x[0], x[1]))
        return [(key, text[:200].replace("\n", " ")) for _, key, text in scored[:k]]

    # ── 短期记忆（会话历史）──
    def recent(self) -> list[dict]:
        """最近对话（短期），无 history_fn 时返回空。"""
        return self._history_fn() if self._history_fn else []

    # ── 长期记忆（语义召回）──
    def recall(self, query: str, k: int = 5) -> list[Any]:
        """从长期语义索引召回相关项，无 searcher 时返回空。"""
        if self._searcher is None:
            return []
        return self._searcher.semantic(query, k)
