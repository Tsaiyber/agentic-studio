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
