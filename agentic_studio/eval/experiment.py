"""对照实验：条件声明、比较表、证伪判读（roadmap E3 / architecture.md §6）。

核心假设预测：开启全部机器（draft-first + 判断队列 triage + 确定性护栏）的条件，应以**更高的
可交付质量**和**更低的人类判断负担**胜过削减条件。falsify 的形式是弱占优——若某削减条件在
质量上不劣、且负担上不高于“全机器”条件，则机器未挣得其位，构成对假设的反证。

本模块只做**判读机制**，不下定论；金标准（人评可交付度、人付出的判断时间）需人类被试，
判读文本明确标注这一边界。
"""

from __future__ import annotations

from pydantic import BaseModel

from agentic_studio.eval.metrics import RunMetrics


class Condition(BaseModel):
    """一次实验条件的声明：记录该 run 如何产生，供 A/B 复现与解读。"""

    name: str
    draft_first: bool = True
    judgment_triage: bool = True       # 判断队列按杠杆排序并只呈高杠杆
    guardrail: bool = True             # number_check + 确定性自纠环
    notes: str = ""

    @property
    def is_full(self) -> bool:
        """三项机器全开 = 假设所主张的“全机器”条件。"""
        return self.draft_first and self.judgment_triage and self.guardrail


def weakly_dominates(a: RunMetrics, b: RunMetrics) -> bool:
    """a 在质量上不劣于 b（完成率不低、保真失败不多）且负担不高于 b（高杠杆 open 不多）。"""
    return (
        a.quality.completion_ratio >= b.quality.completion_ratio
        and a.faithfulness_failures <= b.faithfulness_failures
        and a.burden.high_leverage_open <= b.burden.high_leverage_open
    )


def _ties(a: RunMetrics, b: RunMetrics) -> bool:
    """三轴（完成率/保真失败/高杠杆 open）完全相等 = 无可测差异。"""
    return (
        a.quality.completion_ratio == b.quality.completion_ratio
        and a.faithfulness_failures == b.faithfulness_failures
        and a.burden.high_leverage_open == b.burden.high_leverage_open
    )


def render_comparison(runs: list[RunMetrics]) -> str:
    """渲染条件对照表（markdown）。"""
    if not runs:
        return "（无运行）"
    head = (
        "| 条件 | 完成率 | ok/缺口/错 | 保真失败 | 高杠杆open | 判断项 | 体量(字) | 模型 |\n"
        "| --- | --- | --- | --- | --- | --- | --- | --- |"
    )
    rows = []
    for r in runs:
        q, b = r.quality, r.burden
        rows.append(
            f"| {r.label} | {q.completion_ratio:.0%} "
            f"| {q.sections_ok}/{q.sections_gap}/{q.sections_error} "
            f"| {r.faithfulness_failures} | {b.high_leverage_open} "
            f"| {b.judgment_open}/{b.judgment_items} | {q.chars} | {r.model} |"
        )
    return head + "\n" + "\n".join(rows)


def falsification_verdict(runs: list[RunMetrics], full_label: str) -> str:
    """对照“全机器”条件判读是否出现反证信号。诚实：不证实，只指出反证或未见反证。"""
    full = next((r for r in runs if r.label == full_label), None)
    if full is None:
        return f"未找到全机器条件 '{full_label}'，无法判读。"
    ablations = [r for r in runs if r.label != full_label]
    if not ablations:
        return "仅有全机器条件，无削减条件可对照；falsify 需至少一个 ablation。"

    # 真占优 = 弱占优且非全等（至少一轴严格更好）；全等只是“无可测差异”，非反证。
    dominators = [r.label for r in ablations if weakly_dominates(r, full) and not _ties(r, full)]
    tied = [r.label for r in ablations if _ties(r, full)]
    lines = [f"基准（全机器）：{full_label}  完成率={full.quality.completion_ratio:.0%} "
             f"保真失败={full.faithfulness_failures} 高杠杆open={full.burden.high_leverage_open}"]
    if dominators:
        lines.append(
            "⚠ 反证信号：以下削减条件严格占优于全机器（某轴更优、无一轴更差）——"
            f"机器在这些代理上未挣得其位：{', '.join(dominators)}。"
        )
    elif tied and len(tied) == len(ablations):
        lines.append(
            "⊘ 无可测差异（inconclusive）：削减条件与全机器在各代理上完全相同——本次该机制未被"
            "触发或对此内容无效（如无未着地数字可修）。须换更能触发该机制的任务/领域，或上人评金标准。"
        )
    else:
        note = f"（其中 {', '.join(tied)} 与全机器无差异，inconclusive）" if tied else ""
        lines.append(
            f"未见反证（≠ 证实）：无削减条件占优于全机器{note}。这是支持假设的弱证据；"
            "金标准仍需人评可交付度与人付出的判断时间。"
        )
    lines.append(
        "注：completion_ratio / 保真失败 / 高杠杆open 是自动代理，非金标准。"
        "代理可反证假设，但不能替代人对可交付度的最终判断。"
    )
    return "\n".join(lines)
