"""runtime 承载:统一注册表 + 挂载=可见(harness.md §7/§8,决策 5)。"""

from pathlib import Path

import pytest

from agentic_studio.core.unit import UnitKind
from agentic_studio.workflows.chat_runtime import (
    build_capability_tools,
    build_default_unit_registry,
    build_unit_registry,
    make_runtime_tools,
)


def _skills(tmp_path: Path) -> str:
    root = tmp_path / "skills"
    root.mkdir()
    for name, kind in [
        ("metric-query", "capability"),
        ("grounded-writing", "capability"),
        ("cropland-x", "grounded-write-plugin"),  # 领域 plugin
    ]:
        d = root / name
        d.mkdir()
        (d / "SKILL.md").write_text(
            f"---\nname: {name}\ndescription: d-{name}\nkind: {kind}\n---\nbody",
            encoding="utf-8",
        )
    return str(root)


def _tool(tools, name):
    return next(t for t in tools if t.name == name)


def test_list_skills_hides_unmounted_capabilities(tmp_path):
    tools = make_runtime_tools(_skills(tmp_path), active_capabilities={"metric-query"})
    out = _tool(tools, "list_skills").invoke({})
    assert "metric-query" in out          # 已挂载能力 → 显示
    assert "cropland-x" in out            # 领域 plugin → 始终显示
    assert "grounded-writing" not in out  # 未挂载能力 → 隐藏(决策 5)


def test_launch_skill_gates_unmounted_capability(tmp_path):
    tools = make_runtime_tools(_skills(tmp_path), active_capabilities={"metric-query"})
    launch = _tool(tools, "launch_skill")
    assert "未在本会话挂载" in launch.invoke({"name": "grounded-writing"})  # 未挂载 → 拒绝
    assert "按以下指引执行" in launch.invoke({"name": "metric-query"})      # 已挂载 → 放行
    assert "按以下指引执行" in launch.invoke({"name": "cropland-x"})        # plugin → 放行


def test_default_registry_unifies_caps_and_workflows():
    reg = build_default_unit_registry()
    # capability = 叶子能力 + 4 个 building-block 编排原语（研究子环/fanout/写作微环/number_check）
    assert {m.name for m in reg.list(UnitKind.CAPABILITY)} == {
        "metric-query", "geoio", "plotting", "python-exec",
        "memory", "skills", "compaction", "compute",
        "research-loop", "recursive-fanout", "writing-microloop", "number-check"}
    # grounded-writing 现为真 workflow（组合上述原语）；grounded-write 为向后兼容别名
    assert {m.name for m in reg.list(UnitKind.WORKFLOW)} == {
        "grounded-writing", "grounded-write", "deepresearch"}


def test_mountable_excludes_building_blocks():
    """可挂载集 = 叶子能力 + workflow driver；building-block 原语不可直接挂载（守不变量 9）。"""
    reg = build_default_unit_registry()
    assert {m.name for m in reg.mountable()} == {
        "grounded-writing", "metric-query", "geoio", "plotting", "python-exec",
        "memory", "skills", "compaction", "compute"}
    # building-block 原语注册在案（可被组合）但 agent_facing=False
    assert reg.get("writing-microloop").manifest.agent_facing is False
    assert reg.get("number-check").manifest.agent_facing is False


def test_grounded_writing_workflow_composes_reusable_blocks():
    """grounded-writing workflow 组合四个可复用 building-block 原语（组合显式化）。"""
    reg = build_default_unit_registry()
    gw = reg.get("grounded-writing").manifest
    assert gw.kind is UnitKind.WORKFLOW
    assert set(gw.composes) == {
        "research-loop", "recursive-fanout", "writing-microloop", "number-check"}


def test_resolve_units_grounded_writing_injects_driver_not_blocks():
    """resolve_units(['grounded-writing']) 注入 driver，不注入 building-block 原语。"""
    from agentic_studio.core.unit import ExecutionMode
    from agentic_studio.session.build import resolve_units
    reg = build_default_unit_registry()
    caps, mode = resolve_units(["grounded-writing"], reg)
    assert caps == ["grounded-writing"]            # 只注入 driver
    assert mode is ExecutionMode.GUARDED
    # 别名 grounded-write 递归到同一 driver
    assert resolve_units(["grounded-write"], reg)[0] == ["grounded-writing"]


def test_build_capability_tools_unknown_raises(tmp_path):
    # 不可挂载（未注册或 building-block 原语）→ 装配期清晰报错
    with pytest.raises(ValueError, match="不可挂载"):
        build_capability_tools(str(tmp_path), str(tmp_path), "fake:model", ["nope"])
    # building-block 原语（agent_facing=False）同样不可直接挂载（守不变量 9）
    with pytest.raises(ValueError, match="不可挂载"):
        build_capability_tools(str(tmp_path), str(tmp_path), "fake:model", ["writing-microloop"])


def test_plotting_exposes_render_chart_and_plot(tmp_path):
    # plotting 能力同时给 render_chart(首选,写码产图) 与 plot(自定义 figure)
    tools, _ = build_capability_tools(str(tmp_path), str(tmp_path), "fake:model", ["plotting"])
    assert {"render_chart", "plot"} <= {t.name for t in tools}


def test_build_unit_registry_scans_plugins(tmp_path):
    root = tmp_path / "skills"
    root.mkdir()
    p = root / "cropland-x"
    p.mkdir()
    (p / "outline.yaml").write_text("sections: []\n", encoding="utf-8")
    (p / "datasource.yaml").write_text(
        "kind: metric_postgres\ndsn_env: CROPLAND_DSN\n", encoding="utf-8")
    (p / "SKILL.md").write_text(
        "---\nname: cropland-x\ndescription: 耕地 plugin\nkind: grounded-write-plugin\n---\n",
        encoding="utf-8")

    reg = build_unit_registry(str(root))
    assert [m.name for m in reg.list(UnitKind.PLUGIN)] == ["cropland-x"]   # plugin 入统一注册表
    m = reg.get("cropland-x").manifest
    assert m.description == "耕地 plugin"
    assert m.resources[0].kind == "db" and m.resources[0].ref == "CROPLAND_DSN"
    # 三类同表(capability + workflow + plugin)
    assert reg.list(UnitKind.CAPABILITY) and reg.list(UnitKind.WORKFLOW)
