"""eval/ —— 证伪实验与评测的度量层（roadmap E3 / E2）。

从工作区产物（brief_state.json / judgment_queue.json / trajectory.jsonl）抽取**自动代理度量**，
使 architecture.md §6 的核心假设可被对照实验 falsify。仅依赖 core 与 stdlib，纯函数、可单测。
"""

from agentic_studio.eval.experiment import (
    Condition,
    falsification_verdict,
    render_comparison,
    weakly_dominates,
)
from agentic_studio.eval.human_eval import (
    HumanEvalRecord,
    aggregate_human,
    compare_human,
)
from agentic_studio.eval.metrics import (
    BurdenProxy,
    QualityProxy,
    RunMetrics,
    metrics_from_artifacts,
    metrics_from_workspace,
)

__all__ = [
    "QualityProxy",
    "BurdenProxy",
    "RunMetrics",
    "metrics_from_artifacts",
    "metrics_from_workspace",
    "Condition",
    "render_comparison",
    "weakly_dominates",
    "falsification_verdict",
    "HumanEvalRecord",
    "compare_human",
    "aggregate_human",
]
