"""draft-first vs plan-first toggle（compose.write_section）—— 确定性单测，fake model，无 LLM。

E3 灵魂 ablation 的 toggle：plan_first=True 在 compose 前多一次 plan_section 调用（先定计划再写）。
"""

from agentic_studio.core.judgment import JudgmentItem

_SECTION = {"id": "s1", "title": "标题", "content": "内容要求",
            "key_question": "q", "word_count": 0}
_EVIDENCE = [{"id": "e1", "title": "来源", "text": "无数字的证据文本。", "importance": "high"}]


class _Fake:
    """记录每次 invoke 的 system 提示，返回一段合规正文（引用 e1、无数字 → 不触发扩写/修复）。"""

    def __init__(self) -> None:
        self.syss: list[str] = []

    def invoke(self, messages):
        self.syss.append(messages[0][1])
        return type("R", (), {"content": "本节正文，结论见证据。[e1]"})()


def _patch(monkeypatch):
    import agentic_studio.infra.writing.compose as c
    fakes: list[_Fake] = []

    def fake_get(model_spec, temperature=0.4):
        f = _Fake()
        fakes.append(f)
        return f

    monkeypatch.setattr(c, "get_chat_model", fake_get)
    return c, fakes


def test_draft_first_is_single_compose(monkeypatch):
    c, fakes = _patch(monkeypatch)
    text, items, stats = c.write_section(_SECTION, _EVIDENCE, "fake:model", plan_first=False)
    assert text == "本节正文，结论见证据。[e1]"
    assert len(fakes[-1].syss) == 1            # 只一次 compose
    assert "正文" in fakes[-1].syss[0] and "计划" not in fakes[-1].syss[0]
    assert all(isinstance(i, JudgmentItem) for i in items)


def test_plan_first_adds_a_plan_call(monkeypatch):
    c, fakes = _patch(monkeypatch)
    c.write_section(_SECTION, _EVIDENCE, "fake:model", plan_first=True)
    assert len(fakes[-1].syss) == 2            # plan + compose
    assert "计划" in fakes[-1].syss[0]          # 首调=plan_section
    assert "正文" in fakes[-1].syss[1]          # 次调=compose_section
