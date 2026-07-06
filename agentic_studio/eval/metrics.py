"""证伪实验的代理度量（roadmap E3 / architecture.md §6）。

核心假设：draft-first + 判断队列 + 人在环采样能提升可操作复杂度上限。金标准度量（人付出的
判断次数与时间、最终可交付度）需要人类被试，本模块不替代它们；本模块提供**自动代理度量**，
从工作区产物抽取，使假设可被对照实验 falsify。

诚实边界：代理度量不等于金标准。完成率、grounding 失败数、判断负担是可自动测的代理——它们
足以**反证**（若更简单的条件以同等负担取得同等质量，则机器未挣得其位），但不能替代人对
“可交付度”的最终评判。纯函数，仅依赖 core 与 stdlib，可用合成产物单测。

数据来源：
- brief_state.json：sections[].status(ok/gap/error) 与 run 元信息（可交付度信号，run_brief 产出）。
- judgment_queue.json：items[].type/leverage/status —— 判断负担与保真失败信号。
- trajectory.jsonl：可选，过程负担（仅经 DeepAgentsSession.prompt 的会话才有，run_brief 无）。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from pydantic import BaseModel, Field

# 证据引用标记，如 [FARMLAND_AREA]；grounding 密度的中性代理。
_CITE = re.compile(r"\[[A-Z][A-Z0-9_]+\]")

# 判断条目类型 → 保真失败（grounding 不变量违例）的子集。
_FAITHFULNESS_TYPES = ("ungrounded_number", "contradiction", "dangling_cite")


class QualityProxy(BaseModel):
    """可交付质量的自动代理（越高越好者：completion_ratio；越低越好者：失败/缺口计数）。"""

    sections_total: int = 0
    sections_ok: int = 0
    sections_gap: int = 0
    sections_error: int = 0
    completion_ratio: float = 0.0      # ok / total —— 可交付度代理
    ungrounded_numbers: int = 0        # 数字护栏命中（疑编造/改写）
    contradictions: int = 0            # 保真层 contradicted
    unverified: int = 0                # 载荷性但未核实
    dangling_cites: int = 0            # 引用了不在证据中的 [id]
    gaps: int = 0                      # 覆盖缺口 / 字数不足
    chars: int = 0                     # 输出体量（中性上下文，非评分项）
    cite_markers: int = 0              # 证据引用标记数（grounding 密度，中性）


class BurdenProxy(BaseModel):
    """判断负担的自动代理：呈递给人的高杠杆条目越少越好（同等质量下）。"""

    judgment_items: int = 0
    judgment_open: int = 0
    high_leverage_open: int = 0        # leverage>=4 的 open 项 —— 真正需人裁决的负担
    by_type: dict[str, int] = Field(default_factory=dict)
    by_leverage: dict[int, int] = Field(default_factory=dict)
    # 过程负担（若有 trajectory）
    turns: int = 0
    tool_calls: int = 0
    tool_errors: int = 0
    input_tokens: int = 0              # 过程成本（若 trajectory 带 usage，观测/成本闭环 E2）
    output_tokens: int = 0
    cost: float = 0.0                  # 估算美元（catalog $/Mtok）


class RunMetrics(BaseModel):
    """一次运行（一个实验条件的产物）的代理度量汇总。"""

    label: str = ""
    model: str = ""
    quality: QualityProxy = Field(default_factory=QualityProxy)
    burden: BurdenProxy = Field(default_factory=BurdenProxy)

    @property
    def faithfulness_failures(self) -> int:
        """grounding 不变量违例总数（ungrounded + contradiction + dangling），越低越好。"""
        q = self.quality
        return q.ungrounded_numbers + q.contradictions + q.dangling_cites


def quality_from_artifacts(sections: list[dict], judgments: list[dict]) -> QualityProxy:
    """从 brief_state.sections 与 judgment items 计算质量代理。"""
    total = len(sections)
    ok = sum(1 for s in sections if s.get("status") == "ok")
    gap = sum(1 for s in sections if s.get("status") == "gap")
    err = sum(1 for s in sections if s.get("status") == "error")
    chars = sum(len(s.get("text", "")) for s in sections)
    cites = sum(len(_CITE.findall(s.get("text", ""))) for s in sections)
    by_type: dict[str, int] = {}
    for j in judgments:
        by_type[j.get("type", "")] = by_type.get(j.get("type", ""), 0) + 1
    return QualityProxy(
        sections_total=total, sections_ok=ok, sections_gap=gap, sections_error=err,
        completion_ratio=(ok / total if total else 0.0),
        ungrounded_numbers=by_type.get("ungrounded_number", 0),
        contradictions=by_type.get("contradiction", 0),
        unverified=by_type.get("unverified", 0),
        dangling_cites=by_type.get("dangling_cite", 0),
        gaps=by_type.get("gap", 0),
        chars=chars, cite_markers=cites,
    )


def burden_from_artifacts(judgments: list[dict]) -> BurdenProxy:
    """从 judgment items 计算判断负担代理。"""
    by_type: dict[str, int] = {}
    by_lev: dict[int, int] = {}
    open_n = 0
    high_open = 0
    for j in judgments:
        by_type[j.get("type", "")] = by_type.get(j.get("type", ""), 0) + 1
        lev = int(j.get("leverage", 1))
        by_lev[lev] = by_lev.get(lev, 0) + 1
        if j.get("status", "open") == "open":
            open_n += 1
            if lev >= 4:
                high_open += 1
    return BurdenProxy(
        judgment_items=len(judgments), judgment_open=open_n,
        high_leverage_open=high_open, by_type=by_type, by_leverage=by_lev,
    )


def _process_from_trajectory(steps: list[dict]) -> tuple[int, int, int]:
    """从 trajectory steps 计算 (turns, tool_calls, tool_errors)。"""
    turns = sum(1 for s in steps if s.get("role") == "assistant")
    tool_calls = sum(len(s.get("tools", []) or []) for s in steps)
    tool_errors = sum(
        1 for s in steps for t in (s.get("tools", []) or []) if t.get("is_error")
    )
    return turns, tool_calls, tool_errors


def usage_from_trajectory(steps: list[dict]) -> tuple[int, int, float]:
    """从 trajectory steps 的 usage 汇总 (input_tokens, output_tokens, cost)。"""
    ti = to = 0
    cost = 0.0
    for s in steps:
        u = s.get("usage") or {}
        ti += int(u.get("input") or 0)
        to += int(u.get("output") or 0)
        cost += float(u.get("cost") or 0.0)
    return ti, to, round(cost, 6)


class TrajectoryDigest(BaseModel):
    """一个会话轨迹的可读摘要（观测/学习信号，**消费 E1**；不依赖 brief_state，任意会话皆可）。"""

    steps: int = 0
    turns: int = 0
    tool_calls: int = 0
    tool_errors: int = 0
    error_rate: float = 0.0                              # tool_errors / tool_calls
    tool_freq: dict[str, int] = Field(default_factory=dict)  # 工具使用频次（降序）
    input_tokens: int = 0
    output_tokens: int = 0
    cost: float = 0.0                                    # 估算美元
    errors: list[str] = Field(default_factory=list)      # 回合级错误消息


def trajectory_digest(steps: list[dict]) -> TrajectoryDigest:
    """把一个会话的 trajectory steps 聚成可读摘要（把 E1 从"只录"变"被消费"）。"""
    turns, tool_calls, tool_errors = _process_from_trajectory(steps)
    ti, to, cost = usage_from_trajectory(steps)
    freq: dict[str, int] = {}
    errs: list[str] = []
    for s in steps:
        for t in s.get("tools", []) or []:
            freq[t.get("name", "")] = freq.get(t.get("name", ""), 0) + 1
        if s.get("error"):
            errs.append(str(s["error"]))
    return TrajectoryDigest(
        steps=len(steps), turns=turns, tool_calls=tool_calls, tool_errors=tool_errors,
        error_rate=round(tool_errors / tool_calls, 3) if tool_calls else 0.0,
        tool_freq=dict(sorted(freq.items(), key=lambda kv: -kv[1])),
        input_tokens=ti, output_tokens=to, cost=cost, errors=errs,
    )


def metrics_from_artifacts(
    brief_state: dict,
    judgments: list[dict],
    trajectory: list[dict] | None = None,
    *,
    label: str = "",
) -> RunMetrics:
    """纯函数：从已解析的产物计算 RunMetrics（可用合成产物单测）。"""
    sections = brief_state.get("sections", [])
    quality = quality_from_artifacts(sections, judgments)
    burden = burden_from_artifacts(judgments)
    if trajectory:
        burden.turns, burden.tool_calls, burden.tool_errors = _process_from_trajectory(
            trajectory
        )
        burden.input_tokens, burden.output_tokens, burden.cost = usage_from_trajectory(trajectory)
    model = (brief_state.get("run") or {}).get("model", "")
    return RunMetrics(
        label=label or (brief_state.get("label") or ""),
        model=model, quality=quality, burden=burden,
    )


def _read_json(path: Path, default):
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return default


def metrics_from_workspace(workspace: str, *, label: str = "") -> RunMetrics:
    """从工作区目录读取产物并计算度量。brief_state 缺失则视为空运行。"""
    ws = Path(workspace)
    brief_state = _read_json(ws / "brief_state.json", {})
    jq = _read_json(ws / "judgment_queue.json", {})
    judgments = jq.get("items", []) if isinstance(jq, dict) else []
    trajectory = None
    tj = ws / "trajectory.jsonl"
    if tj.is_file():
        trajectory = [
            json.loads(ln) for ln in tj.read_text(encoding="utf-8").splitlines() if ln.strip()
        ]
    eff_label = label or (brief_state.get("label") or "") or ws.name
    return metrics_from_artifacts(brief_state, judgments, trajectory, label=eff_label)


def digest_from_workspace(workspace: str) -> TrajectoryDigest:
    """从工作区读 trajectory.jsonl → 会话观测摘要（成本/工具/错误）。无轨迹 → 空摘要。"""
    tj = Path(workspace) / "trajectory.jsonl"
    steps = (
        [json.loads(ln) for ln in tj.read_text(encoding="utf-8").splitlines() if ln.strip()]
        if tj.is_file() else []
    )
    return trajectory_digest(steps)
