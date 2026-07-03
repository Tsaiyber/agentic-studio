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


def read_attribute_columns(path: str) -> tuple[list[str], list[list[Any]]]:
    """只读属性表（不解几何/WKB），供聚合统计用——比 read_shapefile 快得多。

    返回 (字段名列表, 按字段的列数组)；列内值已转 python 原生类型。
    """
    import pyogrio

    meta, _fids, _geoms, field_data = pyogrio.raw.read(path, read_geometry=False)
    names = list(meta.get("fields", []))
    cols = [[_py(v) for v in field_data[j]] for j in range(len(names))]
    return names, cols


def aggregate_shapefile(
    path: str,
    *,
    filters: dict[str, str] | None = None,
    group_by: str | None = None,
    area_field: str | None = None,
    top_n: int | None = None,
) -> dict:
    """确定性属性统计：子串过滤（AND）→ 可选分组 → 计数 + 可选数值字段求和。

    纯代码计算，不经模型口算；相同入参与文件必得相同输出。字段名须真实存在，否则报错
    （ValueError，调用方——agent 工具——应先用 read_info 确认字段名）。
    """
    names, cols = read_attribute_columns(path)
    idx = {n: i for i, n in enumerate(names)}

    def _col(field: str) -> list[Any]:
        if field not in idx:
            raise ValueError(f"字段不存在：{field}。可用字段：{', '.join(names)}")
        return cols[idx[field]]

    n = len(cols[0]) if cols else 0
    rows = list(range(n))
    for fname, sub in (filters or {}).items():
        col = _col(fname)
        needle = str(sub)
        rows = [i for i in rows if needle in str(col[i] if col[i] is not None else "")]

    total_count = len(rows)
    acol = _col(area_field) if area_field else None
    total_area = float(sum(acol[i] or 0 for i in rows)) if acol is not None else None

    groups: list[dict[str, Any]] | None = None
    if group_by and total_count > 0:
        gcol = _col(group_by)
        buckets: dict[str, dict[str, Any]] = {}
        for i in rows:
            key = str(gcol[i]) if gcol[i] is not None else "(空)"
            b = buckets.setdefault(key, {"count": 0, "area": 0.0})
            b["count"] += 1
            if acol is not None:
                b["area"] += float(acol[i] or 0)
        sort_key = (lambda kv: kv[1]["area"]) if acol is not None else (lambda kv: kv[1]["count"])
        ordered = sorted(buckets.items(), key=sort_key, reverse=True)
        if top_n:
            ordered = ordered[: max(1, int(top_n))]
        groups = [{"group": k, "count": v["count"], "area": v["area"]} for k, v in ordered]

    return {"count": total_count, "area": total_area, "groups": groups}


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

    @tool
    def shapefile_stats(
        path: str,
        filters: dict[str, str] | None = None,
        group_by: str = "",
        area_field: str = "",
        top_n: int = 0,
    ) -> str:
        """确定性属性统计（过滤+分组+求和，纯代码算，不由模型口算数字）。
        **调用前必须先用 shapefile_info 确认真实字段名**——filters/group_by/area_field
        必须是该文件里真实存在的字段，字段名错误会报错而不是静默返回空结果。
        path 为工作区路径，如 /loaded/<name>/x.shp。
        filters：{字段名: 子串}，逐字段做包含过滤、AND 组合；缺省或空={}=不过滤。
        group_by：可选分组字段；缺省=只给总数/总和，不分组。
        area_field：可选数值字段（如面积列）；给出时总计与各分组都会对它求和。
        top_n：>0 时分组只返回前 N 项（有 area_field 按其降序，否则按 count 降序）；
        0 或缺省=返回全部分组。
        """
        host = resolve_vfs_path(path, mounts, workspace_root)
        try:
            out = aggregate_shapefile(
                host, filters=filters or None, group_by=group_by or None,
                area_field=area_field or None, top_n=top_n or None,
            )
        except Exception as e:  # noqa: BLE001
            return f"统计失败：{type(e).__name__}: {e}"
        head = f"共 {out['count']} 条匹配记录"
        if out["area"] is not None:
            head += f"，{area_field} 合计 {out['area']:.2f}"
        lines = [head + "。"]
        if out["groups"]:
            lines.append(f"按「{group_by}」分组（{len(out['groups'])} 组）：")
            for g in out["groups"]:
                seg = f"  - {g['group']}：{g['count']} 条"
                if area_field:
                    seg += f"，{area_field} 合计 {g['area']:.2f}"
                lines.append(seg)
        return "\n".join(lines)

    return [shapefile_info, read_shapefile_sample, shapefile_stats]
