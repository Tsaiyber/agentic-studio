"""EvidenceProvider —— 证据源抽象（能力与数据源之间的缝）。

plugin 的 outline.yaml 里每节声明证据规格 `{kind: ..., ...args}`；能力层（grounded_brief）
只做 scope 绑定/展开，然后按 kind 派发给 provider 取证据——能力层不知道任何具体数据源。

provider 由 plugin 的 **datasource.yaml** 声明并在此组装（`build_provider_set`）。当前实现
`kind: metric_postgres`（经 MetricStore 安全中介，agent 不写 SQL）；新增数据源 = 新增一个
provider 实现 + 在 `_BUILDERS` 注册，plugin 侧只改 yaml。
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from agentic_studio.infra.data.metric_store import MetricSourceConfig, MetricStore


class EvidenceProvider(Protocol):
    """一种证据规格 kind 的取数器。gather 吃**已绑定 scope** 的规格，返回证据记录列表。"""

    kind: str
    fanout_keys: tuple[str, ...]  # 这些参数若为列表 → 能力层展开成多次调用（如多地区对比）

    def gather(self, spec: dict) -> list[dict]: ...

    def lint(self, spec: dict) -> str | None:
        """静态校验一条**未绑定**规格（$占位跳过）。返回问题描述或 None。"""
        ...


@dataclass
class ProviderSet:
    """一个 plugin 的全部证据 provider + 配套件（scope 校验器 / 可用性说明 / 生命周期）。"""

    providers: dict[str, EvidenceProvider] = field(default_factory=dict)
    # scope 参数 check 名 → 校验器（返回错误消息或 None）
    validators: dict[str, Callable[[Any], str | None]] = field(default_factory=dict)
    availability: Callable[[], str] = lambda: "（本 plugin 未声明数据源）"
    close: Callable[[], None] = lambda: None


def _years_of(v: Any) -> tuple[int, int] | None:
    if not v:
        return None
    lo, hi = int(v[0]), int(v[1])
    return (min(lo, hi), max(lo, hi))


@dataclass
class MetricSeriesProvider:
    """kind=series：某指标在某地区的历年时序 → 一条证据。region 可随 scope 列表展开。"""

    store: MetricStore
    kind: str = "series"
    fanout_keys: tuple[str, ...] = ("region",)

    def gather(self, spec: dict) -> list[dict]:
        e = self.store.as_evidence(
            spec["code"], spec.get("region"), years=_years_of(spec.get("years"))
        )
        return [e] if e else []

    def lint(self, spec: dict) -> str | None:
        code = spec.get("code")
        if not code:
            return "series 规格缺 code"
        if code not in self.store.indicators():
            return f"指标 code 不在白名单：{code}"
        return None


@dataclass
class MetricByRegionProvider:
    """kind=by_region：某指标某年在 parent 下各子地区 → 一条对比证据。

    spec.year 是 plugin 声明的对比年；若 scope 绑了 years 区间则夹到区间内
    （年份语义在 provider，不在能力层）。
    """

    store: MetricStore
    kind: str = "by_region"
    fanout_keys: tuple[str, ...] = ("parent",)

    def gather(self, spec: dict) -> list[dict]:
        year = int(spec["year"])
        yrs = _years_of(spec.get("years"))
        if yrs:
            year = max(yrs[0], min(yrs[1], year))
        e = self.store.region_evidence(
            spec["code"], year, parent=spec.get("parent"), top=int(spec.get("top", 30))
        )
        return [e] if e else []

    def lint(self, spec: dict) -> str | None:
        code = spec.get("code")
        if not code:
            return "by_region 规格缺 code"
        if code not in self.store.indicators():
            return f"指标 code 不在白名单：{code}"
        y = spec.get("year")
        if y is None:
            return "by_region 规格缺 year"
        if not (isinstance(y, int) or (isinstance(y, str) and y.startswith("$"))):
            return f"by_region year 须为整数或 $scope 引用：{y!r}"
        return None


def _build_metric_postgres(cfg: dict, plugin_dir: Path) -> ProviderSet:
    mc = MetricSourceConfig.from_dict(cfg)
    if not mc.dsn_env:
        raise ValueError(f"datasource.yaml（{plugin_dir.name}）缺 dsn_env：DSN 必须经环境变量注入")
    dsn = os.environ.get(mc.dsn_env, "")
    if not dsn:
        raise RuntimeError(
            f"环境变量 {mc.dsn_env} 未设置（plugin {plugin_dir.name} 的数据源 DSN）"
        )
    store = MetricStore(dsn, config=mc)

    def check_region(v: Any) -> str | None:
        r = str(v)
        if r not in store.known_regions():
            return "不在地区维表（名称写错？）"
        if not store.has_data(r):
            return "地区存在但**无指标数据**（数据未覆盖该层级；可调 availability 查看覆盖范围）"
        return None

    return ProviderSet(
        providers={
            "series": MetricSeriesProvider(store),
            "by_region": MetricByRegionProvider(store),
        },
        validators={"region": check_region},
        availability=store.availability_text,
        close=store.close,
    )


_BUILDERS: dict[str, Callable[[dict, Path], ProviderSet]] = {
    "metric_postgres": _build_metric_postgres,
}


def build_provider_set(plugin_dir: str | Path) -> ProviderSet:
    """读 plugin 的 datasource.yaml → 组装 ProviderSet。无声明则返回空集（纯语料 plugin）。"""
    import yaml

    p = Path(plugin_dir)
    f = p / "datasource.yaml"
    if not f.is_file():
        return ProviderSet()
    cfg = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
    kind = cfg.get("kind", "")
    if kind not in _BUILDERS:
        raise ValueError(
            f"未知 datasource kind：{kind!r}（{f}）。已支持：{', '.join(_BUILDERS)}"
        )
    return _BUILDERS[kind](cfg, p)
