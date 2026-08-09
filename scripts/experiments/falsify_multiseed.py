"""实验①-大规模：数字护栏 ablation 的**多种子**版（N 次独立跑，比 mean±range）。
把单跑的"19→2"升级成分布证据——md 金标准的"多种子重复 N≥5"项。
同 falsify_run 的密集 scope(§1+§4)；护栏 ON(full) vs OFF(ablate)，各跑 N 次。
DSN 从 backend config.yaml 派生·打码·口令不打印。

跑法：PYTHONUTF8=1 .venv/Scripts/python.exe scripts/experiments/falsify_multiseed.py
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import yaml  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

from agentic_studio.workflows.grounded_brief import run_brief  # noqa: E402

PLUGIN = "agentic_studio/skills/cropland-spatiotemporal"
MODEL = "deepseek:deepseek-v4-flash"
SCOPE = {"regions": ["四川省"], "sections": ["1", "4"], "breakdown": False}
_CFG = r"E:\WorkSpace\SmartCroplandAnalytics\backend\config.yaml"
N_SEEDS = 5


def _set_dsn() -> None:
    db = yaml.safe_load(open(_CFG, encoding="utf-8"))["database"]["main"]
    os.environ["CROPLAND_DSN"] = (
        f"postgresql://{db['user']}:{db['password']}@{db['host']}:{db['port']}/{db['name']}"
    )


def _run_once(tag: str, ws: str, guardrail: bool) -> tuple[int, int, int]:
    shutil.rmtree(ws, ignore_errors=True)
    rows: list[dict] = []

    def on_event(kind: str, a: dict) -> None:
        if kind == "section_done":
            rows.append(a)

    run_brief(PLUGIN, MODEL, ws, scope=SCOPE, verifier=None, guardrail=guardrail,
              on_event=on_event, parallel=2)
    ung = sum(int(r.get("ungrounded") or 0) for r in rows)
    rep = sum(int(r.get("repairs") or 0) for r in rows)
    chars = sum(int(r.get("wc") or 0) for r in rows)
    return ung, rep, chars


def _summ(name: str, vals: list[int]) -> str:
    n = len(vals)
    mean = sum(vals) / n if n else 0
    return f"{name}: n={n}  mean={mean:.1f}  min={min(vals)}  max={max(vals)}  raw={vals}"


def main() -> None:
    load_dotenv(".env")
    _set_dsn()
    res: dict[str, dict[str, list[int]]] = {
        "full": {"ung": [], "rep": [], "chars": []},
        "ablate": {"ung": [], "rep": [], "chars": []},
    }
    for arm, guard in (("full", True), ("ablate", False)):
        for s in range(N_SEEDS):
            ung, rep, chars = _run_once(arm, f".cache/ms_{arm}_{s}", guard)
            res[arm]["ung"].append(ung)
            res[arm]["rep"].append(rep)
            res[arm]["chars"].append(chars)
            print(f"[{arm} seed={s}] 未着地={ung}  修复={rep}  字数={chars}", flush=True)

    print("\n========== 实验①-大规模 多种子（N=%d）==========" % N_SEEDS)
    print(_summ("full(护栏ON)  未着地数字", res["full"]["ung"]))
    print(_summ("ablate(护栏OFF)未着地数字", res["ablate"]["ung"]))
    print(_summ("full   修复轮", res["full"]["rep"]))
    print(_summ("full   字数", res["full"]["chars"]))
    print(_summ("ablate 字数", res["ablate"]["chars"]))
    fm = sum(res["full"]["ung"]) / N_SEEDS
    am = sum(res["ablate"]["ung"]) / N_SEEDS
    print(f"\n护栏效应：ablate {am:.1f} → full {fm:.1f}  未着地数字均值"
          f"（降 {(1 - fm / am) * 100:.0f}%）" if am else "")


if __name__ == "__main__":
    main()
