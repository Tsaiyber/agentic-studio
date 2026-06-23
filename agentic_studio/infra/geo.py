"""读取 shapefile（.shp）几何与属性——高性能、最小依赖。

- **pyogrio**（GDAL C 核 + 可选 Arrow）：读 195M+ 的 .shp 远快于 fiona/pyshp；`raw.read` 返回
  numpy + WKB，不拉 geopandas/pyarrow。
- **shapely**（已在核心 deps）：WKB → 几何对象。

pyogrio 在 `geo` extra（可选）。仅 infra 可 import 这些重库（架构 §2.5）。
"""

from __future__ import annotations

import os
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


# ── geoio capability：把读 .shp 暴露成 agent 工具（tool ⊂ capability，platform §1）──


def resolve_vfs_path(vfs_path: str, mounts: dict[str, str], workspace_root: str) -> str:
    """把 VFS 路径（如 /loaded/cjwh/x.shp）解析回宿主真实路径（pyogrio 读磁盘需要）。

    按最长前缀匹配 mounts（VFS 前缀→宿主路径）；都不匹配则当作工作区内相对路径。
    """
    for prefix in sorted(mounts or {}, key=len, reverse=True):
        p = prefix.rstrip("/")
        if vfs_path == p or vfs_path.startswith(p + "/"):
            rest = vfs_path[len(p):].lstrip("/")
            return os.path.join(mounts[prefix], rest)
    return os.path.join(workspace_root, vfs_path.lstrip("/"))


def make_geo_tools(mounts: dict[str, str], workspace_root: str) -> list:
    """geoio capability 的工具集：shapefile_info（元数据）+ read_shapefile_sample（抽样要素）。

    工具收 VFS 路径、内部解析到宿主路径再用 pyogrio 读。返回摘要/抽样（不把上万要素灌进上下文）。
    """
    from langchain_core.tools import tool

    @tool
    def shapefile_info(path: str) -> str:
        """读 shapefile(.shp) 元数据：几何类型、要素数、坐标系(CRS)、字段名。
        path 为工作区路径，如 /loaded/<name>/x.shp。"""
        host = resolve_vfs_path(path, mounts, workspace_root)
        try:
            i = read_info(host)
        except Exception as e:  # noqa: BLE001
            return f"读取失败：{type(e).__name__}: {e}"
        return (f"几何={i['geometry_type']} 要素={i['features']} CRS={i['crs']}\n"
                f"字段({len(i['fields'])})：{', '.join(map(str, i['fields']))}")

    @tool
    def read_shapefile_sample(path: str, n: int = 5) -> str:
        """读 shapefile 前 n 个要素（几何类型 + 属性）。大文件只抽样、不全载。
        path 为工作区路径，如 /loaded/<name>/x.shp。"""
        host = resolve_vfs_path(path, mounts, workspace_root)
        try:
            out = read_shapefile(host, max_features=max(1, min(int(n), 50)))
        except Exception as e:  # noqa: BLE001
            return f"读取失败：{type(e).__name__}: {e}"
        lines = [f"几何={out['geometry_type']} CRS={out['crs']} 读到 {out['count']} 要素："]
        for feat in out["features"]:
            g = feat["geometry"]
            props = dict(list(feat["properties"].items())[:5])
            lines.append(f"  {g.geom_type if g is not None else 'None'}  {props}")
        return "\n".join(lines)

    return [shapefile_info, read_shapefile_sample]
