"""热加载/卸载的资源增减（build.apply_resource_delta）—— 纯函数单测，无 LLM/无引擎。"""

from agentic_studio.core.unit import SessionSpec
from agentic_studio.session.build import apply_resource_delta


def _spec(**kw) -> SessionSpec:
    base = {"session_id": "s", "workspace_root": "/ws"}
    base.update(kw)
    return SessionSpec(**base)


def test_add_and_remove_mounts():
    spec = _spec(mounts={"/data": "/host/data"})
    out = apply_resource_delta(spec, add_mounts={"/refs": "/host/refs"},
                               remove_mounts=["/data"])
    assert out.mounts == {"/refs": "/host/refs"}
    assert spec.mounts == {"/data": "/host/data"}     # 原 spec 不被改（纯函数）


def test_add_db_overrides_same_alias_and_remove():
    spec = _spec(db_specs=[("crop", "dsn-old"), ("hydro", "dsn-h")])
    out = apply_resource_delta(spec, add_db=[("crop", "dsn-new")], remove_db=["hydro"])
    assert ("crop", "dsn-new") in out.db_specs
    assert all(a != "hydro" for a, _ in out.db_specs)   # 卸载 hydro
    assert len([a for a, _ in out.db_specs if a == "crop"]) == 1  # 同 alias 覆盖、不重复


def test_corpus_load_and_unload():
    spec = _spec(corpus_dir="/c")
    assert apply_resource_delta(spec, corpus_dir="").corpus_dir is None   # "" = 卸载
    assert apply_resource_delta(spec, corpus_dir=None).corpus_dir == "/c"  # None = 不变
    assert apply_resource_delta(spec, corpus_dir="/c2").corpus_dir == "/c2"


def test_noop_delta_returns_equivalent_spec():
    spec = _spec(mounts={"/a": "/x"}, db_specs=[("d", "dsn")])
    out = apply_resource_delta(spec)
    assert out.mounts == spec.mounts and out.db_specs == spec.db_specs
