"""shapefile 读取（infra/geo.py）—— 对 pyogrio 自带的 Natural Earth 夹具跑，无需外部数据。"""

import pathlib

import pytest

pytest.importorskip("pyogrio")
pytest.importorskip("shapely")

import pyogrio  # noqa: E402

from agentic_studio.infra.geo import read_info, read_shapefile  # noqa: E402

_FIX = (pathlib.Path(pyogrio.__file__).parent / "tests" / "fixtures"
        / "naturalearth_lowres" / "naturalearth_lowres.shp")
_skip = pytest.mark.skipif(not _FIX.exists(), reason="pyogrio 未捆绑测试夹具")


@_skip
def test_read_info_metadata_only():
    info = read_info(str(_FIX))
    assert info["features"] > 100                       # ~177 国家
    assert "Polygon" in (info["geometry_type"] or "")    # MultiPolygon/Polygon
    assert info["crs"]                                   # 有坐标系
    assert len(info["fields"]) > 0


@_skip
def test_read_shapefile_features_and_geometry():
    out = read_shapefile(str(_FIX), max_features=3)
    assert out["count"] == 3
    feat = out["features"][0]
    assert feat["geometry"] is not None
    assert feat["geometry"].geom_type in ("Polygon", "MultiPolygon")  # shapely 几何
    assert isinstance(feat["properties"], dict) and feat["properties"]  # 有属性


def test_resolve_vfs_path():
    import os

    from agentic_studio.infra.geo import resolve_vfs_path
    mounts = {"/loaded/cjwh": os.path.join("D:", "heritage")}
    got = resolve_vfs_path("/loaded/cjwh/sub/a.shp", mounts, os.path.join("D:", "ws"))
    assert os.path.normpath(got) == os.path.normpath(os.path.join("D:", "heritage", "sub", "a.shp"))
    miss = resolve_vfs_path("/notes.md", mounts, os.path.join("D:", "ws"))  # 不匹配→工作区
    assert os.path.normpath(miss) == os.path.normpath(os.path.join("D:", "ws", "notes.md"))


@_skip
def test_geoio_tools_read_via_vfs_path():
    import pytest
    pytest.importorskip("langchain_core")
    from agentic_studio.infra.geo import make_geo_tools

    tools = {t.name: t for t in make_geo_tools({"/loaded/ne": str(_FIX.parent)}, "/ws")}
    assert set(tools) == {"shapefile_info", "read_shapefile_sample", "shapefile_stats"}
    info = tools["shapefile_info"].invoke({"path": "/loaded/ne/naturalearth_lowres.shp"})
    assert "要素" in info and "CRS" in info
    sample = tools["read_shapefile_sample"].invoke(
        {"path": "/loaded/ne/naturalearth_lowres.shp", "n": 2})
    assert "Polygon" in sample


def test_geoio_capability_registered_and_built():
    import pytest
    pytest.importorskip("langchain_core")
    from agentic_studio.core.unit import UnitKind
    from agentic_studio.workflows.chat_runtime import (
        DEFAULT_UNIT_REGISTRY,
        build_capability_tools,
    )
    assert DEFAULT_UNIT_REGISTRY.get("geoio").manifest.kind is UnitKind.CAPABILITY
    tools, _closers = build_capability_tools(
        "/sk", "/ws", "m", ["geoio"], full_body=False, mounts={"/loaded/x": "/host/x"})
    names = {getattr(t, "name", "") for t in tools}
    assert {"shapefile_info", "read_shapefile_sample"} <= names
