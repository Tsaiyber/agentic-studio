"""E3 证伪实验比较器：对多个工作区产物计算代理度量并对照判读（architecture.md §6 / roadmap E3）。

用法：
  uv run python scripts/experiments/falsify.py <full_ws> <ablation_ws> [...] [--full-label NAME]

每个工作区需含 brief_state.json（可选 judgment_queue.json、trajectory.jsonl）。第一个工作区
默认为“全机器”基准，或用 --full-label 指定其 label。在**现有产物**上即可运行，无需 LLM。

这是 E3 的“apparatus”层：度量与判读已可独立运行；产生受控 A/B 数据（draft-first / 护栏开关
的真实管线 toggle、活体跑、人评金标准）是 E3-phase-2，见 roadmap。
"""

import argparse

from agentic_studio.eval import (
    falsification_verdict,
    metrics_from_workspace,
    render_comparison,
)


def main() -> None:
    ap = argparse.ArgumentParser(description="E3 证伪实验比较器")
    ap.add_argument("workspaces", nargs="+", help="≥2 个条件的工作区目录")
    ap.add_argument("--full-label", default=None, help="全机器基准的 label（默认取第一个）")
    args = ap.parse_args()

    runs = [metrics_from_workspace(w) for w in args.workspaces]
    print(render_comparison(runs))
    print()
    print(falsification_verdict(runs, args.full_label or runs[0].label))


if __name__ == "__main__":
    main()
