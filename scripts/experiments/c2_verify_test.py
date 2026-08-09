"""实验 C2（并行核验=更对）：核验层 ablation——run_brief 带 Verifier vs 不带（都开护栏）。
Verifier 在写作子环回证据核对论断（保真）；比残留保真违例（未着地数字/矛盾/悬空引用）。
单跑×2 臂为方向性结果（方差见②/多种子）。DSN 派生·打码·口令不打印。

跑法：PYTHONUTF8=1 .venv/Scripts/python.exe scripts/experiments/c2_verify_test.py
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import yaml  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

from agentic_studio.eval import metrics_from_workspace, render_comparison  # noqa: E402
from agentic_studio.infra.research.verify import Verifier  # noqa: E402
from agentic_studio.workflows.grounded_brief import run_brief  # noqa: E402

PLUGIN = "agentic_studio/skills/cropland-spatiotemporal"
MODEL = "deepseek:deepseek-v4-flash"
SCOPE = {"regions": ["四川省"], "sections": ["1", "4"], "breakdown": False}
_CFG = r"E:\WorkSpace\SmartCroplandAnalytics\backend\config.yaml"


def _set_dsn() -> None:
    db = yaml.safe_load(open(_CFG, encoding="utf-8"))["database"]["main"]
    os.environ["CROPLAND_DSN"] = (
        f"postgresql://{db['user']}:{db['password']}@{db['host']}:{db['port']}/{db['name']}"
    )


def _run(tag: str, ws: str, with_verifier: bool) -> None:
    shutil.rmtree(ws, ignore_errors=True)
    rows: list[dict] = []
    vcaught = [0]

    def on_event(kind: str, a: dict) -> None:
        if kind == "section_done":
            rows.append(a)
        elif kind == "W:verify" and a.get("verdict") not in (None, "supported", "ok"):
            vcaught[0] += 1

    verifier = Verifier(MODEL) if with_verifier else None
    print(f"\n=== 跑 [{tag}]  verifier={'ON' if with_verifier else 'OFF'} ===")
    run_brief(PLUGIN, MODEL, ws, scope=SCOPE, verifier=verifier, guardrail=True,
              on_event=on_event, parallel=2)
    ung = sum(int(r.get("ungrounded") or 0) for r in rows)
    dang = sum(len(r.get("dangling") or []) for r in rows)
    print(f"  [{tag}] 未着地数字={ung}  悬空引用={dang}  verifier捕获={vcaught[0]}")


def main() -> None:
    load_dotenv(".env")
    _set_dsn()
    with_ws, without_ws = ".cache/c2_verify", ".cache/c2_noverify"
    _run("verify", with_ws, with_verifier=True)
    _run("no-verify", without_ws, with_verifier=False)
    v = metrics_from_workspace(with_ws, label="verify")
    nv = metrics_from_workspace(without_ws, label="no-verify")
    print("\n========== C2 核验层对照 ==========")
    print(render_comparison([v, nv]))


if __name__ == "__main__":
    main()
