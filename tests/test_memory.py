"""分层记忆门面（infra/memory.py）—— 确定性单测，fake 注入，无 LLM。"""

from agentic_studio.infra.memory import Memory


def test_work_memory_note_read_list(tmp_path):
    m = Memory(str(tmp_path))
    p = m.note("耕地结论", "四川耕地先降后升。")
    assert p.endswith(".md")
    assert m.read("耕地结论") == "四川耕地先降后升。"
    assert m.read("不存在") is None
    m.note("第二条", "x")
    assert set(m.notes()) == {"耕地结论", "第二条"}


def test_key_sanitized(tmp_path):
    m = Memory(str(tmp_path))
    m.note("a/b c:d", "v")              # 非法文件名字符 → 归一
    assert m.notes() == ["a_b_c_d"]
    assert m.read("a/b c:d") == "v"     # 同 key 归一后可回读


def test_recent_and_recall_optional(tmp_path):
    # 无注入 → 短期/长期都空
    bare = Memory(str(tmp_path))
    assert bare.recent() == [] and bare.recall("q") == []

    # 注入 fake history_fn + searcher
    class _S:
        def semantic(self, query, k):
            return [f"hit:{query}:{k}"]

    m = Memory(str(tmp_path), history_fn=lambda: [{"role": "user", "content": "hi"}], searcher=_S())
    assert m.recent() == [{"role": "user", "content": "hi"}]
    assert m.recall("耕地", k=3) == ["hit:耕地:3"]
