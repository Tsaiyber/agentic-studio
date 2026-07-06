"""上下文压缩能力（workspace-as-state 形态）：compact → /progress.md → read_progress。"""

import pytest

pytest.importorskip("langchain_core")

from agentic_studio.workflows.chat_runtime import make_compaction_tools  # noqa: E402


def _tools(tmp_path):
    return {t.name: t for t in make_compaction_tools("skills", str(tmp_path), "fake:model", [])}


def test_compact_writes_structured_checkpoint(tmp_path):
    t = _tools(tmp_path)
    out = t["compact"].invoke({
        "done": "完成分层记忆能力",
        "key_facts": "179 测绿；memory/skills/compaction 已注册",
        "open_items": "compact 能力单测",
        "next_step": "跑全套 + ruff",
    })
    assert "/progress.md" in out
    body = (tmp_path / "progress.md").read_text(encoding="utf-8")
    assert "# 进展检查点" in body
    assert "## 已完成" in body and "完成分层记忆能力" in body
    assert "## 关键事实" in body and "## 未决" in body and "## 下一步" in body


def test_compact_minimal_and_read_progress(tmp_path):
    t = _tools(tmp_path)
    assert "尚无进展检查点" in t["read_progress"].invoke({})  # 未 compact → 提示
    t["compact"].invoke({"done": ""})                          # 只有空 done
    body = (tmp_path / "progress.md").read_text(encoding="utf-8")
    assert "## 已完成\n（无）" in body
    assert "## 关键事实" not in body                            # 空字段不写
    # read_progress 找回
    got = t["read_progress"].invoke({})
    assert "# 进展检查点" in got


def test_compact_overwrites(tmp_path):
    t = _tools(tmp_path)
    t["compact"].invoke({"done": "第一版"})
    t["compact"].invoke({"done": "第二版"})
    body = (tmp_path / "progress.md").read_text(encoding="utf-8")
    assert "第二版" in body and "第一版" not in body           # 同调覆盖
