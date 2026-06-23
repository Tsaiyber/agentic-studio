"""读取 shapefile（.shp）几何与属性——高性能、最小依赖。

- **pyogrio**（GDAL C 核 + 可选 Arrow）：读 195M+ 的 .shp 远快于 fiona/pyshp；`raw.read` 返回
  numpy + WKB，不拉 geopandas/pyarrow。
- **shapely**（已在核心 deps）：WKB → 几何对象。

pyogrio 在 `geo` extra（可选）。仅 infra 可 import 这些重库（架构 §2.5）。
"""

from __future__ import annotations

from typing import Any


def read_info(path: str) -> dict:
    """只读 .shp 元数据（不载入要素，极快）：几何类型 / 要素数 / CRS / 字段名。"""
    import pyogrio

    info = pyogrio.read_info(path)
    return {
        "geometry_type": info.get("geometry_type"),
        "features": int(info.get("features", 0) or 0),
        "crs": info.get("crs"),
        "fields": list(info.get("fields", [])),
    }


def _py(v: Any) -> Any:  # numpy 标量 → python
    return v.item() if hasattr(v, "item") else v


def read_shapefile(path: str, *, max_features: int | None = None) -> dict:
    """读 .shp → {geometry_type, crs, count, fields, features:[{geometry(shapely), properties}]}。

    max_features 限制读入要素数（大文件先抽样）；None=全读。几何用 shapely.from_wkb 解 WKB。
    """
    import pyogrio
    import shapely

    kw = {} if max_features is None else {"max_features": max_features}
    meta, _fids, geoms, field_data = pyogrio.raw.read(path, **kw)
    names = list(meta.get("fields", []))
    n = len(geoms) if geoms is not None else 0
    feats = []
    for i in range(n):
        geom = shapely.from_wkb(bytes(geoms[i])) if geoms[i] is not None else None
        props = {names[j]: _py(field_data[j][i]) for j in range(len(names))}
        feats.append({"geometry": geom, "properties": props})
    return {
        "geometry_type": meta.get("geometry_type"),
        "crs": meta.get("crs"),
        "count": n,
        "fields": names,
        "features": feats,
    }
