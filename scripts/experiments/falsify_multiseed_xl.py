"""实验①-XL（规模 ~10×）：数字护栏 ablation，全章节(§1–§4)+breakdown(21市州)，多种子 N=5。
比 falsify_multiseed（§1+§4 无 breakdown）数字量约 10×——更密集、更接近真实长报告。
护栏 ON(full) vs OFF(ablate) 各 N 次，比 mean/中位/range。DSN 派生·打码·口令不打印。

跑法：PYTHONUTF8=1 .venv/Scripts/python.exe scripts/experiments/falsify_multiseed_xl.py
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
SCOPE = {"regions": ["四川省"], "sections": ["1", "2", "3", "4"], "breakdown": True}  # ~10×
_CFG = r"E:\WorkSpace\SmartCroplandAnalytics\backend\config.yaml"
N_SEEDS = 5


def _set_dsn() -> None:
    db = yaml.safe_load(open(_CFG, encoding="utf-8"))["database"]["main"]
    os.environ["CROPLAND_DSN"] = (
        f"postgresql://{db['user']}:{db['password']}@{db['host']}:{db['port']}/{db['name']}"
    )


def _run_once(ws: str, guardrail: bool) -> tuple[int, int, int, int]:
    shutil.rmtree(ws, ignore_errors=True)
    rows: list[dict] = []

    def on_event(kind: str, a: dict) -> None:
        if kind == "section_done":
            rows.append(a)

    run_brief(PLUGIN, MODEL, ws, scope=SCOPE, verifier=None, guardrail=guardrail,
              on_event=on_event, parallel=3)
    ung = sum(int(r.get("ungrounded") or 0) for r in rows)
    rep = sum(int(r.get("repairs") or 0) for r in rows)
    chars = sum(int(r.get("wc") or 0) for r in rows)
    return ung, rep, chars, len(rows)


def _median(xs: list[int]) -> float:
    s = sorted(xs)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def _summ(name: str, v: list[int]) -> str:
    return (f"{name}: n={len(v)} mean={sum(v) / len(v):.1f} median={_median(v):.1f} "
            f"min={min(v)} max={max(v)} raw={v}")


def main() -> None:
    load_dotenv(".env")
    _set_dsn()
    res = {"full": {"ung": [], "rep": [], "chars": [], "secs": []},
           "ablate": {"ung": [], "rep": [], "chars": [], "secs": []}}
    for arm, guard in (("full", True), ("ablate", False)):
        for s in range(N_SEEDS):
            ung, rep, chars, nsec = _run_once(f".cache/msxl_{arm}_{s}", guard)
            res[arm]["ung"].append(ung)
            res[arm]["rep"].append(rep)
            res[arm]["chars"].append(chars)
            res[arm]["secs"].append(nsec)
            print(f"[{arm} seed={s}] 节={nsec} 未着地={ung} 修复={rep} 字数={chars}", flush=True)

    print(f"\n========== 实验①-XL（全章节+breakdown，N={N_SEEDS}）==========")
    print(_summ("full(护栏ON)  未着地", res["full"]["ung"]))
    print(_summ("ablate(护栏OFF)未着地", res["ablate"]["ung"]))
    print(_summ("full 修复轮", res["full"]["rep"]))
    print(_summ("full 字数", res["full"]["chars"]))
    print(_summ("ablate 字数", res["ablate"]["chars"]))
    print(_summ("full 节数", res["full"]["secs"]))
    fm, am = sum(res["full"]["ung"]) / N_SEEDS, sum(res["ablate"]["ung"]) / N_SEEDS
    if am:
        print(f"\n护栏效应：ablate {am:.1f} → full {fm:.1f} 未着地均值（降 {(1 - fm / am) * 100:.0f}%）"
              f"；中位 {_median(res['ablate']['ung']):.0f} → {_median(res['full']['ung']):.0f}")


if __name__ == "__main__":
    main()
