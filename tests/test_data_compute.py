"""数据计算骨架（B1，最小可跑）—— 组织数据→受控计算→确定性 grounded 输出 端到端。"""

from agentic_studio.workflows.data_compute import run_compute_brief


def test_run_compute_brief_end_to_end(tmp_path):
    inputs = {"levels.csv": "level,area\n100,5\n110,8\n"}
    code = (
        "import csv\n"
        "rows = list(csv.DictReader(open('inputs/levels.csv')))\n"
        "cap = sum(float(r['area']) for r in rows)\n"        # 简化"库容"
        "open('outputs/capacity.txt', 'w').write(str(cap))\n"
        "print('capacity', cap)\n"
    )
    r = run_compute_brief(inputs, code, str(tmp_path), title="库容计算")
    assert r["ok"] and r["outputs"] == ["capacity.txt"]

    ms = (tmp_path / "manuscript.md").read_text(encoding="utf-8")
    assert "# 库容计算" in ms
    assert "capacity.txt" in ms and "13.0" in ms                 # 结果数字来自 outputs（5+8）
    # 计算 grounding：溯源段带代码/输入/结果指纹
    assert "溯源（计算 grounding）" in ms and "代码指纹" in ms
    assert "levels.csv=`" in ms and "capacity.txt=`" in ms
    assert (tmp_path / "compute" / "manifest.json").is_file()


def test_run_compute_brief_failure_reported(tmp_path):
    r = run_compute_brief({}, "raise ValueError('boom')\n", str(tmp_path))
    assert r["ok"] is False
    ms = (tmp_path / "manuscript.md").read_text(encoding="utf-8")
    assert "计算失败" in ms and "boom" in ms
