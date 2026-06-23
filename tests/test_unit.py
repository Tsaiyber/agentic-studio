"""功能承载契约 + 注册表(harness.md §6/§7)。"""

import pytest

from agentic_studio.core.unit import (
    ExecutionMode,
    ResourceNeed,
    SessionSpec,
    UnitKind,
    UnitManifest,
    UnitRegistry,
)


def test_manifest_defaults_and_routing():
    m = UnitManifest(name="metric-query", kind=UnitKind.CAPABILITY)
    assert m.execution_mode is ExecutionMode.AUTONOMOUS  # 默认全自主
    assert m.routing_key() == "metric-query"             # 路由键默认 = name
    assert UnitManifest(name="x", kind=UnitKind.CAPABILITY, routing="@x").routing_key() == "@x"


def test_manifest_serializable_roundtrip():
    m = UnitManifest(
        name="grounded-write",
        kind=UnitKind.WORKFLOW,
        execution_mode=ExecutionMode.GUARDED,
        tools=["gw_generate"],
        resources=[ResourceNeed(kind="db", ref="CROPLAND_DSN")],
        composes=["research"],
    )
    again = UnitManifest.model_validate(m.model_dump())
    assert again == m
    assert again.resources[0].kind == "db" and again.resources[0].mode == "read"


def test_registry_register_get_list_contains():
    reg = UnitRegistry()
    cap = UnitManifest(name="metric-query", kind=UnitKind.CAPABILITY)
    wf = UnitManifest(name="grounded-write", kind=UnitKind.WORKFLOW)
    sentinel = object()
    reg.register(cap, lambda: sentinel, origin="builtin")
    reg.register(wf, origin="builtin")

    assert "metric-query" in reg
    assert reg.get("metric-query").factory() is sentinel
    assert set(reg.names()) == {"metric-query", "grounded-write"}
    assert [m.name for m in reg.list(UnitKind.CAPABILITY)] == ["metric-query"]
    assert [m.name for m in reg.list(UnitKind.WORKFLOW)] == ["grounded-write"]


def test_registry_unknown_raises():
    with pytest.raises(KeyError, match="未知功能"):
        UnitRegistry().get("nope")


def test_session_spec_defaults_and_roundtrip():
    s = SessionSpec(session_id="studio", workspace_root="/ws",
                    units=["grounded-writing", "metric-query"], created="2026-06-21")
    assert s.model == "deepseek:deepseek-chat" and s.enable_web is False
    assert SessionSpec.model_validate(s.model_dump()) == s


def test_registry_duplicate_raises_unless_override():
    reg = UnitRegistry()
    base = UnitManifest(name="plotting", kind=UnitKind.CAPABILITY, description="通用绘图")
    reg.register(base, origin="builtin")
    # 撞名报错
    with pytest.raises(ValueError, match="功能名重复"):
        reg.register(UnitManifest(name="plotting", kind=UnitKind.CAPABILITY), origin="x")
    # 领域派生:override 覆盖(plugin 版优先)
    derived = UnitManifest(
        name="plotting", kind=UnitKind.CAPABILITY, description="cropland 专用绘图"
    )
    reg.register(derived, origin="cropland", override=True)
    assert reg.get("plotting").manifest.description == "cropland 专用绘图"
    assert reg.get("plotting").origin == "cropland"


def test_resolve_units_composes_and_strictness():
    from agentic_studio.session.build import resolve_units
    reg = UnitRegistry()
    reg.register(UnitManifest(name="research", kind=UnitKind.CAPABILITY), origin="builtin")
    reg.register(
        UnitManifest(name="gw", kind=UnitKind.CAPABILITY, execution_mode=ExecutionMode.GUARDED),
        origin="builtin",
    )
    reg.register(
        UnitManifest(name="brief", kind=UnitKind.WORKFLOW,
                     execution_mode=ExecutionMode.GUARDED, composes=["research", "gw"]),
        origin="builtin",
    )
    caps, mode = resolve_units(["brief"], reg)
    assert caps == ["research", "gw"]          # composes 递归并入、去重保序
    assert mode is ExecutionMode.GUARDED       # 取最严档


def test_resolve_units_autonomous_default_and_dedup():
    from agentic_studio.session.build import resolve_units
    reg = UnitRegistry()
    reg.register(UnitManifest(name="a", kind=UnitKind.CAPABILITY), origin="builtin")
    caps, mode = resolve_units(["a", "a"], reg)
    assert caps == ["a"] and mode is ExecutionMode.AUTONOMOUS


def test_build_rejects_scripted():
    from agentic_studio.core.unit import SessionSpec
    from agentic_studio.session.build import build
    reg = UnitRegistry()
    reg.register(
        UnitManifest(name="sx", kind=UnitKind.WORKFLOW, execution_mode=ExecutionMode.SCRIPTED),
        origin="builtin",
    )
    spec = SessionSpec(session_id="t", workspace_root="/tmp/x", units=["sx"])
    with pytest.raises(NotImplementedError, match="scripted"):
        build(spec, skills_root="/skills", registry=reg)


def test_build_guarded_rejects_extra_tools():
    # 闸（platform §8.1）：guarded 档禁运行期注入工具（含裸 spawn）
    from agentic_studio.core.unit import SessionSpec
    from agentic_studio.session.build import build
    reg = UnitRegistry()
    reg.register(
        UnitManifest(name="g", kind=UnitKind.CAPABILITY, execution_mode=ExecutionMode.GUARDED),
        origin="builtin",
    )
    spec = SessionSpec(session_id="t", workspace_root="/tmp/x", units=["g"])
    with pytest.raises(ValueError, match="guarded"):
        build(spec, skills_root="/skills", registry=reg, extra_tools=[lambda: None])


def test_build_validates_db_resource():
    # F1：已解析功能声明的 db 资源不可满足 → 装配期清晰报错
    from agentic_studio.core.unit import ResourceNeed, SessionSpec
    from agentic_studio.session.build import build
    reg = UnitRegistry()
    reg.register(
        UnitManifest(name="needs-db", kind=UnitKind.CAPABILITY,
                     resources=[ResourceNeed(kind="db", ref="NOPE_DSN")]),
        origin="builtin",
    )
    spec = SessionSpec(session_id="t", workspace_root="/tmp/x", units=["needs-db"])
    with pytest.raises(ValueError, match="NOPE_DSN"):
        build(spec, skills_root="/skills", registry=reg)


def test_build_validates_corpus_resource(tmp_path):
    # F1：corpus 资源路径不存在 → 装配期清晰报错（非 db 资源校验）
    from agentic_studio.core.unit import ResourceNeed, SessionSpec
    from agentic_studio.session.build import build
    reg = UnitRegistry()
    reg.register(
        UnitManifest(name="needs-corpus", kind=UnitKind.CAPABILITY,
                     resources=[ResourceNeed(kind="corpus", ref=str(tmp_path / "nope"))]),
        origin="builtin",
    )
    spec = SessionSpec(session_id="t", workspace_root="/tmp/x", units=["needs-corpus"])
    with pytest.raises(ValueError, match="corpus"):
        build(spec, skills_root="/skills", registry=reg)


def test_plugin_targets_validation():
    reg = UnitRegistry()
    reg.register(UnitManifest(name="grounded-write", kind=UnitKind.WORKFLOW), origin="builtin")
    reg.register(
        UnitManifest(name="cropland", kind=UnitKind.PLUGIN, targets=["grounded-write"]),
        origin="plugin",
    )
    assert reg.validate_targets() == []  # 指向已注册的 workflow 骨架 → 通过
    reg.register(
        UnitManifest(name="badplug", kind=UnitKind.PLUGIN, targets=["no-such-wf"]),
        origin="plugin",
    )
    problems = reg.validate_targets()
    assert len(problems) == 1
    assert "badplug" in problems[0] and "no-such-wf" in problems[0]
