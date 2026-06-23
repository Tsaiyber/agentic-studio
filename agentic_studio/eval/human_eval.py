"""人评金标准的测量结构（roadmap E3 / architecture.md §6 灵魂）。

核心赌注：draft-first + 判断队列 + 人在环采样**抬高人可操作的复杂度上限**——本质是"单位人判断
撬动的可交付度"。代理度量测不到它（见 experiment.py），金标准必须由**人类被试**读出三个数：
可交付度、付出的判断次数、付出的时间。

本模块只提供**测量与判读结构**（人填数 → 方向/聚合），**不运行研究、不下结论**：
- 产出两条件的稿件 → draft-first toggle（`compose.write_section(plan_first=…)`）；
- 记录人判断次数/时间 → E1 trajectory recorder + 判断队列裁决日志；
- 单被试只给**方向**；结论需 N 被试 + 统计检验（配对），本模块对此明确标注。
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class HumanEvalRecord(BaseModel):
    """一名被试在一个条件下的金标准读数（人填）。"""

    condition: str                         # 如 "draft-first" / "plan-first"
    deliverability: int = Field(ge=1, le=5)  # 可交付度 1–5（人评，越高越好）
    judgment_count: int = Field(ge=0)        # 人付出的判断次数（裁决/修改/驳回）
    minutes: float = Field(ge=0)             # 人付出的时间（分钟）
    subject: str = ""                        # 被试标识（聚合/配对用）
    notes: str = ""

    @property
    def per_judgment(self) -> float:
        """单位人判断撬动的可交付度（核心赌注的操作化：越高=人判断带宽被放得越大）。"""
        return self.deliverability / max(self.judgment_count, 1)

    @property
    def per_minute(self) -> float:
        """单位时间撬动的可交付度。"""
        return self.deliverability / max(self.minutes, 1e-9)


def compare_human(draft: HumanEvalRecord, plan: HumanEvalRecord, *, tol: float = 0.1) -> str:
    """单被试 draft-first vs plan-first 判读。诚实：单样本只给方向，不下结论。"""
    d, p = draft.per_judgment, plan.per_judgment
    ratio = d / p if p else float("inf")
    if abs(d - p) <= tol * max(d, p, 1e-9):
        head = f"≈ 单被试无明显方向（draft={d:.2f} vs plan={p:.2f} 可交付/判断，差<{tol:.0%}）。"
    elif d > p:
        head = (f"→ 本被试 draft-first 方向占优（{d:.2f} vs {p:.2f} 可交付/判断，"
                f"×{ratio:.2f}）：同等判断撬动更多可交付，与核心赌注一致。")
    else:
        head = (f"← 本被试 plan-first 方向占优（{p:.2f} vs {d:.2f} 可交付/判断）："
                "对核心赌注是反向信号。")
    return head + "\n注：单被试只给方向，**不构成结论**——需 N 名被试 + 配对统计检验。"


def aggregate_human(records: list[HumanEvalRecord], *, min_subjects: int = 8) -> dict:
    """按条件聚合金标准读数（均值 per_judgment / per_minute），并标注样本量是否足够下结论。"""
    by_cond: dict[str, list[HumanEvalRecord]] = {}
    for r in records:
        by_cond.setdefault(r.condition, []).append(r)
    summary: dict[str, dict] = {}
    for cond, rs in by_cond.items():
        n = len(rs)
        summary[cond] = {
            "n": n,
            "mean_per_judgment": sum(r.per_judgment for r in rs) / n,
            "mean_per_minute": sum(r.per_minute for r in rs) / n,
            "mean_deliverability": sum(r.deliverability for r in rs) / n,
        }
    n_min = min((v["n"] for v in summary.values()), default=0)
    conclusive = n_min >= min_subjects
    return {
        "by_condition": summary,
        "conclusive": conclusive,
        "note": (
            f"样本足够（每条件 n≥{min_subjects}）：可上配对统计检验下结论。"
            if conclusive else
            f"⊘ 样本不足（最小 n={n_min} < {min_subjects}）：仅描述性方向，**不能**下结论。"
        ),
    }
