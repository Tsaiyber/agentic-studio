"""A3 跨-plugin 组合（grounded_brief.compose_briefs / run_brief_multi）—— 确定性单测，无 LLM。"""

from pathlib import Path

from agentic_studio.workflows import grounded_brief as gb


def test_compose_briefs_merges_chapters():
    out = gb.compose_briefs(
        [{"plugin": "land", "manuscript": "# 耕地\nbody-land"},
         {"plugin": "water", "manuscript": "# 水文\nbody-water"}],
        title="综合",
    )
    assert "# 综合" in out
    assert "body-land" in out and "body-water" in out
    assert "land、water" in out          # 领域清单
    assert out.count("\n---\n") == 2     # 每 plugin 一节分隔


def test_run_brief_multi_orchestrates(tmp_path, monkeypatch):
    # run_brief 替身：各写各的子产物（不跑真 brief、不调 LLM），验编排+合成
    def _fake_run_brief(pdir, model, ws, **kw):
        name = Path(pdir).name
        Path(ws).mkdir(parents=True, exist_ok=True)
        Path(ws, "manuscript.md").write_text(f"# {name}\nbody-{name}", encoding="utf-8")
        return {"manuscript_path": str(Path(ws, "manuscript.md")), "gaps": [f"gap-{name}"]}

    monkeypatch.setattr(gb, "run_brief", _fake_run_brief)
    out_ws = str(tmp_path / "out")
    res = gb.run_brief_multi(["/a/p1", "/b/p2"], "fake:model", out_ws, title="合")
    assert res["parts"] == 2 and res["plugins"] == ["p1", "p2"]
    assert set(res["gaps"]) == {"gap-p1", "gap-p2"}
    merged = Path(out_ws, "manuscript.md").read_text(encoding="utf-8")
    assert "body-p1" in merged and "body-p2" in merged      # 两 plugin 都进了合成稿
    assert Path(out_ws, "parts", "p1", "manuscript.md").is_file()  # 子产物隔离
