"""E3 phase-2 组件 sweep（cropland §1，数字密集）：full / no-guardrail / no-expand 三条对照。

隔离两个可自动测量的写作微环机制：
- guardrail（number_check 驱动的确定性自纠修复）→ 影响保真（未着地数字）。
- expand（字数扩写环）→ 影响完整性（体量 / 字数不足缺口）。
其余相同（同 scope、同证据来源 DB、同模型、verifier 关）。

跑法：PYTHONUTF8=1 .venv/Scripts/python.exe scripts/experiments/falsify_sweep.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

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
SCOPE = {"regions": ["四川省"], "sections": ["1"], "breakdown": False}
_CFG = r"E:\WorkSpace\SmartCroplandAnalytics\backend\config.yaml"

CONDITIONS = [
    ("full", {"guardrail": True, "max_expand": None}),
    ("no-guard", {"guardrail": False, "max_expand": None}),
    ("no-expand", {"guardrail": True, "max_expand": 0}),
]


def _set_dsn() -> None:
    db = yaml.safe_load(open(_CFG, encoding="utf-8"))["database"]["main"]
    os.environ["CROPLAND_DSN"] = (
        f"postgresql://{db['user']}:{db['password']}@{db['host']}:{db['port']}/{db['name']}"
    )


def main() -> None:
    load_dotenv(".env")
    _set_dsn()
    runs = []
    for label, kw in CONDITIONS:
        ws = f".cache/e3_{label}"
        import shutil
        shutil.rmtree(ws, ignore_errors=True)
        sums = {"ung": 0, "rep": 0}

        def on_event(kind: str, a: dict, _s=sums, _label=label) -> None:
            if kind == "section_done":
                _s["ung"] += int(a.get("ungrounded") or 0)
                _s["rep"] += int(a.get("repairs") or 0)
                print(f"  [{_label}] {a['id']}  {a.get('wc')}字  "
                      f"未着地数字={a.get('ungrounded')}  修复轮={a.get('repairs')}")

        print(f"\n=== 跑 [{label}]  {kw} ===")
        run_brief(PLUGIN, MODEL, ws, scope=SCOPE, verifier=None, on_event=on_event,
                  parallel=2, **kw)
        m = metrics_from_workspace(ws, label=label)
        runs.append((m, sums))

    print("\n========== E3 phase-2 组件 sweep（cropland §1）==========")
    print(render_comparison([m for m, _ in runs]))
    print("\n--- 精确计数（事件）---")
    for m, s in runs:
        print(f"{m.label:10s}: ungrounded={s['ung']}  repairs={s['rep']}  chars={m.quality.chars}")
    print()
    print(falsification_verdict([m for m, _ in runs], "full"))


if __name__ == "__main__":
    main()
