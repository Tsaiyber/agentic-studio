"""分层记忆：Memory.search（长期召回）+ memory capability 工具（infra/memory.py, chat_runtime）。"""

import pytest

from agentic_studio.infra.memory import Memory


def test_memory_search_ranks_by_relevance(tmp_path):
    mem = Memory(str(tmp_path))
    mem.note("user_prefs", "用户偏好中文，喜欢简洁直接的表达")
    mem.note("task", "写一份耕地简报，范围四川省 2020-2023")
    mem.note("misc", "无关内容")
    hits = mem.search("耕地简报")
    assert hits and hits[0][0] == "task"          # 最相关的 key 排第一
    assert "耕地" in hits[0][1]                     # 片段带命中内容
    assert mem.search("不存在的主题xyz") == []      # 无命中 → 空


def test_memory_search_empty_query(tmp_path):
    assert Memory(str(tmp_path)).search("  ") == []


def _mem_tools(tmp_path):
    pytest.importorskip("langchain_core")
    from agentic_studio.workflows.chat_runtime import make_memory_tools
    tools = make_memory_tools("skills", str(tmp_path), "fake:model", [])
    return {t.name: t for t in tools}


def test_memory_capability_remember_recall_list_search(tmp_path):
    t = _mem_tools(tmp_path)
    assert set(t) == {"remember", "recall", "list_memory", "search_memory"}
    # 记 → 落盘持久（跨回合/续跑仍在）
    assert "已记住" in t["remember"].invoke({"key": "open_q", "text": "下次接着做数据面板"})
    assert (tmp_path / "memory" / "open_q.md").read_text(encoding="utf-8") == "下次接着做数据面板"
    # 回取
    assert t["recall"].invoke({"key": "open_q"}) == "下次接着做数据面板"
    assert "无「nope」" in t["recall"].invoke({"key": "nope"})
    # 列举
    assert "open_q" in t["list_memory"].invoke({})
    # 长期召回（不确定 key 时按内容找回）
    out = t["search_memory"].invoke({"query": "数据面板"})
    assert "open_q" in out


def test_memory_capability_registered_mountable():
    from agentic_studio.core.unit import UnitKind
    from agentic_studio.workflows.chat_runtime import build_default_unit_registry
    reg = build_default_unit_registry()
    m = reg.get("memory").manifest
    assert m.kind is UnitKind.CAPABILITY and m.agent_facing is True
    assert "memory" in {x.name for x in reg.mountable()}  # 可挂进会话
