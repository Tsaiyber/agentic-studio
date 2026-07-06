"""自扩展 harness：运行期自造/加载/卸载 skill + 会话技能被 list/launch 发现（chat_runtime）。"""

import pytest

pytest.importorskip("langchain_core")

from agentic_studio.workflows.chat_runtime import (  # noqa: E402
    make_runtime_tools,
    make_skills_tools,
)


def _builtin(tmp_path) -> str:
    """内置 skills 根：放一个占位内置能力 skill（用于测重名保护）。"""
    root = tmp_path / "builtin"
    (root / "metric-query").mkdir(parents=True)
    (root / "metric-query" / "SKILL.md").write_text(
        "---\nname: metric-query\ndescription: 内置\nkind: capability\n---\nbody", encoding="utf-8")
    return str(root)


def _skill_tools(builtin, ws):
    return {t.name: t for t in make_skills_tools(builtin, str(ws), "fake:model", [])}


def test_create_skill_writes_and_discoverable(tmp_path):
    builtin, ws = _builtin(tmp_path), tmp_path / "ws"
    t = _skill_tools(builtin, ws)
    assert set(t) == {"create_skill", "load_skill", "unload_skill"}
    out = t["create_skill"].invoke(
        {"name": "周报流程", "description": "按固定模板出周报", "instructions": "1. 收集\n2. 汇总"})
    assert "已创建" in out
    f = ws / "skills" / "周报流程" / "SKILL.md"
    assert f.is_file() and "kind: skill" in f.read_text(encoding="utf-8")

    # 会话技能被 runtime 工具发现 + 拉起（无需重建引擎）
    rt = {x.name: x for x in make_runtime_tools(builtin, set(), session_skills=str(ws / "skills"))}
    listing = rt["list_skills"].invoke({})
    assert "周报流程" in listing and "会话" in listing
    launched = rt["launch_skill"].invoke({"name": "周报流程"})
    assert "按以下指引执行" in launched and "1. 收集" in launched


def test_create_skill_refuses_builtin_name(tmp_path):
    builtin, ws = _builtin(tmp_path), tmp_path / "ws"
    t = _skill_tools(builtin, ws)
    out = t["create_skill"].invoke(
        {"name": "metric-query", "description": "x", "instructions": "y"})
    assert "重名" in out
    assert not (ws / "skills" / "metric-query").exists()  # 未覆盖内置


def test_load_and_unload_skill(tmp_path):
    builtin, ws = _builtin(tmp_path), tmp_path / "ws"
    # 外部现成 skill 目录
    ext = tmp_path / "ext"
    ext.mkdir()
    (ext / "SKILL.md").write_text(
        "---\nname: x\ndescription: 外部\nkind: skill\n---\n步骤", encoding="utf-8")
    t = _skill_tools(builtin, ws)
    assert "已加载" in t["load_skill"].invoke({"source": str(ext), "name": "外部技能"})
    assert (ws / "skills" / "外部技能" / "SKILL.md").is_file()
    # 卸载
    assert "已卸载" in t["unload_skill"].invoke({"name": "外部技能"})
    assert not (ws / "skills" / "外部技能").exists()
    # 卸载不存在的 → 提示
    assert "没有" in t["unload_skill"].invoke({"name": "外部技能"})


def test_runtime_tools_no_session_dir_unchanged(tmp_path):
    # 无 session_skills（默认）→ 行为与旧版一致（只扫内置）
    builtin = _builtin(tmp_path)
    rt = {x.name: x for x in make_runtime_tools(builtin, {"metric-query"})}
    assert "metric-query" in rt["list_skills"].invoke({})
