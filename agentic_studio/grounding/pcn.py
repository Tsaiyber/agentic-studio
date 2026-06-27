"""Proof-Carrying Numbers (PCN) 核验器 —— 显示值按策略对源真值机检。

移植自 worldbank/pcn 的 `pcn-core`（MIT + World Bank IGO Rider；arXiv:2509.06902）。
核心思想：交付物里显示的每个数都绑定到一个**源真值 claim**，由**渲染/收尾层**（非模型）
按声明的 policy 机检；未通过即标 unverified（fail-closed）。

相比"逐字出现在证据里"的子集检查，policy 核验能正确放过格式差异（千分位 1,234=1234、
百分号 5.7%=0.057、缩写 1.2M=1_200_000、四舍五入、容差、区间、年份），少误报、可扩。

policy 取值：
- {"type": "exact"}                 字符串去千分位/% 后相等
- {"type": "rounded", "decimals": n} 四舍五入到 n 位相等
- {"type": "tolerance", "tolerance": t} 相对误差 ≤ t
- {"type": "percent"|"abbr"|"ratio"|"range"|"year"}  对应解析后相等/命中
- {"type": "auto"}                  依次尝试上述（默认；2% 容差兜底）
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

_strip_re = re.compile(r"[  ,]")


def _strip(s: str) -> str:
    return _strip_re.sub("", s)


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def _try_float(s: str) -> float | None:
    try:
        return float(s)
    except ValueError:
        return None


def _abbr(s: str) -> float | None:
    """解析 1.2k / 3m / 4b 缩写为数值。"""
    m = re.match(r"^([+-]?\d+(?:\.\d+)?)([kmb])?$", s.strip(), flags=re.I)
    if not m:
        return None
    n = float(m.group(1))
    unit = (m.group(2) or "").lower()
    mult = 1e3 if unit == "k" else 1e6 if unit == "m" else 1e9 if unit == "b" else 1.0
    return n * mult


def _pct(s: str) -> float | None:
    """'5.7%' → 0.057；'5.7' → 5.7。"""
    t = s.strip()
    is_pct = t.endswith("%")
    num = t[:-1] if is_pct else t
    try:
        n = float(num.replace(",", "").replace(" ", ""))
    except ValueError:
        return None
    return n / 100.0 if is_pct else n


def _ratio(s: str) -> float | None:
    """'3 in 4' / '3/4' / '3:4' → 0.75。"""
    m = re.match(r"^\s*(\d+(?:\.\d+)?)\s*(?:in|/|:)\s*(\d+(?:\.\d+)?)\s*$", s, flags=re.I)
    if not m:
        return None
    a, b = float(m.group(1)), float(m.group(2))
    if b == 0:
        return None
    return a / b


def _range(s: str) -> tuple[float, float] | None:
    """'between 10 and 20' / '10-20' / '10 to 20' → (10, 20)。"""
    compact = _norm(s.lower())
    m = re.search(r"between\s+([^\s]+)\s+(?:and|to)\s+([^\s]+)", compact)
    if not m:
        m = re.match(r"^([^\s]+)\s*(?:–|-|to)\s*([^\s]+)$", compact)
    if not m:
        return None
    a_s, b_s = m.group(1), m.group(2)
    a = _abbr(_strip(a_s)) or _try_float(a_s)
    b = _abbr(_strip(b_s)) or _try_float(b_s)
    if a is None or b is None:
        return None
    return (min(a, b), max(a, b))


def _rounded(a: float, b: float, d: int) -> bool:
    return round(a, d) == round(b, d)


def _tol(a: float, b: float, t: float) -> bool:
    if a == 0 and b == 0:
        return True
    denom = max(1e-12, max(abs(a), abs(b)))
    return abs(a - b) / denom <= t


@dataclass(frozen=True)
class Claim:
    """源真值 claim：value 必填，country/date 为可选维度（与 PCN 一致）。"""

    value: Any
    country: str | None = None
    date: str | Any | None = None


def compare_by_policy(inner_text: str, claim: Claim, policy: dict) -> bool:
    """显示文本 inner_text 是否在 policy 下匹配 claim.value（faithful port）。"""
    inner_raw = str(_norm(str(inner_text)))
    claim_raw = str(claim.value if claim.value is not None else "").strip()
    ptype = policy.get("type", "auto")

    def exact() -> bool:
        return _strip(inner_raw.replace("%", "")) == _strip(claim_raw.replace("%", ""))

    if ptype in ("exact", "auto"):
        if exact():
            return True
        if ptype == "exact":
            return False

    inner_abbr, claim_abbr = _abbr(_strip(inner_raw.lower())), _abbr(_strip(claim_raw.lower()))
    inner_pct, claim_pct = _pct(inner_raw), _pct(claim_raw)
    inner_ratio, claim_ratio = _ratio(inner_raw), _ratio(claim_raw)

    if ptype == "abbr":
        return inner_abbr is not None and claim_abbr is not None and inner_abbr == claim_abbr
    if ptype == "percent":
        return inner_pct is not None and claim_pct is not None and inner_pct == claim_pct
    if ptype == "ratio":
        return inner_ratio is not None and claim_ratio is not None and inner_ratio == claim_ratio
    if ptype == "range":
        r = _range(inner_raw)
        claim_num = claim_abbr or claim_pct or claim_ratio or _try_float(claim_raw)
        return r is not None and claim_num is not None and r[0] <= claim_num <= r[1]
    if ptype == "year":
        m1 = re.search(r"\b(19|20)\d{2}\b", inner_raw)
        m2 = re.search(r"\b(19|20)\d{2}\b", claim_raw)
        return bool(m1 and m2 and int(m1.group(0)) == int(m2.group(0)))

    inner_num = inner_pct or inner_abbr or inner_ratio or _try_float(inner_raw)
    claim_num = claim_pct or claim_abbr or claim_ratio or _try_float(claim_raw)

    if ptype == "rounded":
        return (inner_num is not None and claim_num is not None
                and _rounded(inner_num, claim_num, int(policy["decimals"])))
    if ptype == "tolerance":
        return (inner_num is not None and claim_num is not None
                and _tol(inner_num, claim_num, float(policy["tolerance"])))

    if ptype == "auto":
        if inner_pct is not None and claim_pct is not None and inner_pct == claim_pct:
            return True
        if inner_abbr is not None and claim_abbr is not None and inner_abbr == claim_abbr:
            return True
        if inner_ratio is not None and claim_ratio is not None and inner_ratio == claim_ratio:
            return True
        if inner_num is not None and claim_num is not None and _rounded(inner_num, claim_num, 0):
            return True
        if inner_num is not None and claim_num is not None and _tol(inner_num, claim_num, 0.02):
            return True
        r = _range(inner_raw)
        if r is not None and claim_num is not None and r[0] <= claim_num <= r[1]:
            return True
        return False

    return False


def verify_number(displayed: str, source_value: Any, policy: dict | None = None) -> bool:
    """便捷：显示值是否对得上单个源真值（默认 auto policy）。"""
    return compare_by_policy(displayed, Claim(value=source_value), policy or {"type": "auto"})


def matches_any(displayed: str, source_values: Any, policy: dict | None = None) -> bool:
    """便捷：显示值是否对得上**任一**源真值（数字护栏用：正文数字 vs 本节证据数字集）。"""
    pol = policy or {"type": "auto"}
    for v in source_values:
        if compare_by_policy(displayed, Claim(value=v), pol):
            return True
    return False
