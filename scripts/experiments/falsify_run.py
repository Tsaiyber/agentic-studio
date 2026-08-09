"""E3 phase-2 受控 ablation：同一任务，确定性自纠护栏 ON vs OFF，活体跑 + 对照判读。

测的假设组件：写作微环的**确定性自纠护栏**（number_check 驱动的定向修复）是否降低交付物的
保真失败（未着地数字）。number_check 始终测量并入队，guardrail 只控制是否**修复**——故 OFF
不会有"检测盲区"，对照公平。verifier 关闭，以隔离这一确定性组件（不混入 LLM 保真）。

跑法（需 DEEPSEEK_API_KEY；DSN 从 backend config.yaml 派生注入；plugin 有图表 → viz extra）：
  PYTHONUTF8=1 .venv/Scripts/python.exe scripts/experiments/falsify_run.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import os  # noqa: E402

import yaml  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

from agentic_studio.eval import (  # noqa: E402
    falsification_verdict,
    metrics_from_workspace,
    render_comparison,
)
from agentic_studio.workflows.grounded_brief import run_brief  # noqa: E402

PLUGIN = "agentic_studio/skills/cropland-spatiotemporal"
MODEL = "deepseek:deepseek-v4-flash"
SCOPE = {"regions": ["四川省"], "sections": ["1", "4"], "breakdown": False}  # §1+§4（含派生数字）
_CFG = r"E:\WorkSpace\SmartCroplandAnalytics\backend\config.yaml"


def _set_dsn() -> None:
    db = yaml.safe_load(open(_CFG, encoding="utf-8"))["database"]["main"]
    os.environ["CROPLAND_DSN"] = (
        f"postgresql://{db['user']}:{db['password']}@{db['host']}:{db['port']}/{db['name']}"
    )


def _collector(tag: str):
    rows: list[dict] = []

    def on_event(kind: str, a: dict) -> None:
        if kind == "section_done":
            rows.append(a)
            print(f"  [{tag}] {a['id']}  {a.get('wc')}字  未着地数字={a.get('ungrounded')}  "
                  f"修复轮={a.get('repairs')}  悬空={a.get('dangling')}")
    return on_event, rows


def _run(tag: str, ws: str, guardrail: bool) -> list[dict]:
    import shutil
    shutil.rmtree(ws, ignore_errors=True)
    on_event, rows = _collector(tag)
    print(f"\n=== 跑 [{tag}]  guardrail={guardrail}  scope={SCOPE} ===")
    run_brief(PLUGIN, MODEL, ws, scope=SCOPE, verifier=None, guardrail=guardrail,
              on_event=on_event, parallel=2)
    return rows


def main() -> None:
    load_dotenv(".env")
    _set_dsn()
    full_ws, ablate_ws = ".cache/e3_full", ".cache/e3_ablate"
    full_rows = _run("full", full_ws, guardrail=True)
    ablate_rows = _run("ablate", ablate_ws, guardrail=False)

    full = metrics_from_workspace(full_ws, label="full")
    ablate = metrics_from_workspace(ablate_ws, label="ablate")

    def _sum(rows, key):
        return sum(int(r.get(key) or 0) for r in rows)

    print("\n========== E3 phase-2 对照 ==========")
    print(render_comparison([full, ablate]))
    fu, fr = _sum(full_rows, "ungrounded"), _sum(full_rows, "repairs")
    au, ar = _sum(ablate_rows, "ungrounded"), _sum(ablate_rows, "repairs")
    print("\n--- 精确计数（来自事件，不受判断队列入队上限影响）---")
    print(f"full   : ungrounded={fu}  repairs={fr}  (repairs>0 表示护栏确实触发)")
    print(f"ablate : ungrounded={au}  repairs={ar}")
    print()
    print(falsification_verdict([full, ablate], "full"))


if __name__ == "__main__":
    main()
