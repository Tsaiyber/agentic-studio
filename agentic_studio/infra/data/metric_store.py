"""MetricStore —— 指标数据库的**安全中介取数层**（架构「DB 双通道」之安全版）。

设计原则：**agent 永不写 SQL、永不直连库**。只暴露一组**具名、只读、参数化**的取数原语，
SQL 全部在本文件内写死、仅以白名单内的 indicator_code / region_name / year 作绑定参数：

- **只读**：连接后即 `SET default_transaction_read_only = on` + `statement_timeout`，服务端拒写/拒慢。
- **白名单**：indicator_code 必须在 `*_meta` 加载的集合内、region 必须在 region 维表内，否则拒绝。
- **无字符串拼接**：表名固定（两个宽表视图），值走参数占位符。
- **产物是证据**：`as_evidence()` 把时序/分区数据渲染成带出处 `[db:...]` 的证据记录，
  与语料证据同构（{id,title,text,importance,source}），直接喂 grounded-write 的 write_section。

依赖 psycopg（sync）。DSN 由调用方传入（敏感信息不进库、不硬编码）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

_RAW_VIEW = "vw_region_time_indicator_raw"
_DERIVED_VIEW = "vw_region_time_indicator_derived"
_PROVINCE = "四川省"


def _summarize(s: "MetricSeries") -> str:
    """确定性派生摘要：期初/期末/累计变化/变化率/年均——放进证据，免模型自算（防算术错）。"""
    if len(s.points) < 2:
        return ""
    (y0, v0), (yn, vn) = s.points[0], s.points[-1]
    delta = vn - v0
    span = yn - y0
    word = "增加" if delta > 0 else ("减少" if delta < 0 else "持平")
    parts = [
        f"期初{y0}年{v0:.2f}{s.unit}、期末{yn}年{vn:.2f}{s.unit}",
        f"累计{word}{abs(delta):.2f}{s.unit}",
    ]
    if v0:
        parts.append(f"变化率{delta / v0 * 100:+.2f}%")
    if span:
        parts.append(f"年均{delta / span:+.2f}{s.unit}")
    return "派生量（确定性计算，可直接引用）：" + "、".join(parts) + "。"


@dataclass
class MetricSeries:
    """一个 (指标 × 地区) 的历年时序。"""

    code: str
    name: str
    unit: str
    region: str
    points: list[tuple[int, float]]  # [(year, value)] 按年升序

    def value_at(self, year: int) -> float | None:
        for y, v in self.points:
            if y == year:
                return v
        return None


class MetricStore:
    """安全取数层：连接一个指标库，暴露具名只读查询 + 证据渲染。"""

    def __init__(self, dsn: str, *, statement_timeout_ms: int = 5000) -> None:
        import psycopg

        self._conn = psycopg.connect(dsn, connect_timeout=5, autocommit=True)
        with self._conn.cursor() as cur:
            cur.execute("SET default_transaction_read_only = on")
            cur.execute(f"SET statement_timeout = {int(statement_timeout_ms)}")
        # 白名单：指标 code→(name,unit,kind)；地区集合。启动时一次性加载。
        self._meta: dict[str, tuple[str, str, str]] = {}
        self._regions: set[str] = set()
        self._load_allowlist()

    # ───────────────────────── 内部：白名单加载 ─────────────────────────
    def _q(self, sql: str, params: tuple = ()) -> list[tuple]:
        with self._conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchall()

    def _load_allowlist(self) -> None:
        for code, name, unit in self._q("select code,name,unit from raw_indicator_meta"):
            self._meta[code] = (name, unit, "raw")
        for code, name, unit in self._q("select code,name,unit from derived_indicator_meta"):
            self._meta[code] = (name, unit, "derived")
        self._regions = {r[0] for r in self._q("select name from region")}

    def _check(self, code: str, region: str) -> str:
        if code not in self._meta:
            raise ValueError(f"未知指标 code：{code}（不在白名单 *_meta）")
        if region not in self._regions:
            raise ValueError(f"未知地区：{region}（不在 region 维表）")
        return self._DERIVED_VIEW if self._meta[code][2] == "derived" else self._RAW_VIEW

    _RAW_VIEW = _RAW_VIEW
    _DERIVED_VIEW = _DERIVED_VIEW

    # ───────────────────────── 具名只读查询 ─────────────────────────
    def indicators(self) -> dict[str, tuple[str, str, str]]:
        """全部可用指标 code→(name,unit,kind)。"""
        return dict(self._meta)

    def years(self) -> list[int]:
        rows = self._q("select distinct year from time_dimension order by year")
        return [int(r[0]) for r in rows if r[0] is not None]

    def series(
        self, code: str, region: str = _PROVINCE, *, years: tuple[int, int] | None = None
    ) -> MetricSeries:
        """某指标在某地区的历年时序（具名查询，参数化、只读）。years=(lo,hi) 可限定年份区间。"""
        view = self._check(code, region)
        sql = (
            f"select year, value from {view} "
            "where indicator_code = %s and region_name = %s and year is not null"
        )
        params: tuple = (code, region)
        if years:
            sql += " and year between %s and %s"
            params += (int(years[0]), int(years[1]))
        rows = self._q(sql + " order by year", params)
        name, unit, _ = self._meta[code]
        pts = [(int(y), float(v)) for y, v in rows if v is not None]
        return MetricSeries(code=code, name=name, unit=unit, region=region, points=pts)

    def available_regions(self) -> dict[str, list[str]]:
        """实际**有指标数据**的地区，按层级分组（用于诚实提示"有没有这个粒度"）。"""
        rows = self._q(
            "select r.level, v.region_name from "
            f"(select distinct region_name from {self._RAW_VIEW}) v "
            "join region r on r.name = v.region_name order by r.level, v.region_name"
        )
        out: dict[str, list[str]] = {}
        for level, name in rows:
            out.setdefault(level, []).append(name)
        return out

    def has_data(self, region: str) -> bool:
        """该地区是否有指标数据（区县通常无 → 诚实返回 False）。"""
        return bool(self._q(
            f"select 1 from {self._RAW_VIEW} where region_name = %s limit 1", (region,)
        ))

    def by_region(self, code: str, year: int, *, parent: str = _PROVINCE) -> list[tuple[str, float]]:
        """某指标某年在 parent 下各子地区（市州）的值，按值降序。"""
        view = self._check(code, parent)
        rows = self._q(
            f"select v.region_name, v.value from {view} v "
            "join region r on r.name = v.region_name "
            "join region p on p.id = r.parent_id "
            "where v.indicator_code = %s and v.year = %s and p.name = %s and v.value is not null "
            "order by v.value desc",
            (code, int(year), parent),
        )
        return [(rn, float(val)) for rn, val in rows]

    # ───────────────────────── 证据渲染（喂 grounded-write）─────────────────────────
    def as_evidence(
        self, code: str, region: str = _PROVINCE, *, years: tuple[int, int] | None = None
    ) -> dict[str, Any] | None:
        """把历年时序渲染成一条证据记录（{id,title,text,importance,source}）。

        DB 为权威源 → importance=very_high（compose 可直接断言，见 §8 佐证强度）。
        text 是紧凑事实表述，含出处 code，供 write_section 以 [id] 引用。years 限定年份区间。
        """
        s = self.series(code, region, years=years)
        if not s.points:
            return None
        body = "；".join(f"{y}年 {v:.2f}{s.unit}" for y, v in s.points)
        # 证据 id 须为 [0-9A-Za-z_]（与 compose 的 [id] 引用正则一致）。省级用 code，其它地区附数字后缀。
        rsuffix = "" if region == _PROVINCE else f"_{abs(hash(region)) % 10000}"
        nid = f"{code}{rsuffix}"
        text = f"{region}{s.name}（{s.unit}）历年数据：{body}。{_summarize(s)}来源：耕地时空演变数据库指标 {code}。"
        return {
            "id": nid,
            "title": f"{region}{s.name}历年",
            "text": text,
            "importance": "very_high",
            "source": f"smart_cropland_analytics:{code}",
        }

    def region_evidence(self, code: str, year: int, *, parent: str = _PROVINCE, top: int = 21) -> dict[str, Any] | None:
        """把某年各市州的值渲染成一条证据记录（分区对比用）。"""
        rows = self.by_region(code, year, parent=parent)[:top]
        if not rows:
            return None
        name, unit, _ = self._meta[code]
        body = "；".join(f"{rn} {v:.2f}{unit}" for rn, v in rows)
        nid = f"{code}_R{year}"
        text = f"{year}年{parent}各市（州）{name}（{unit}）：{body}。来源：耕地时空演变数据库指标 {code}。"
        return {
            "id": nid,
            "title": f"{year}年各市州{name}",
            "text": text,
            "importance": "very_high",
            "source": f"smart_cropland_analytics:{code}",
        }

    def close(self) -> None:
        try:
            self._conn.close()
        except Exception:  # noqa: BLE001
            pass
