"""Exp C1（并行分解猜想）：同一多子节简报，run_brief parallel=1(顺序) vs N(并行)。
量墙钟时间 + 保真(未着地数字)是否不变——swarm 论点 C1 的代理（用 brief 自带并行，
非 infra/swarm 运行时）。DSN 从 backend config.yaml 派生注入、打码、口令不打印。

跑法：PYTHONUTF8=1 .venv/Scripts/python.exe scripts/experiments/swarm_c1_test.py
"""

from __future__ import annotations

import os
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import yaml  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

from agentic_studio.workflows.grounded_brief import run_brief  # noqa: E402

PLUGIN = "agentic_studio/skills/cropland-spatiotemporal"
MODEL = "deepseek:deepseek-v4-flash"
SCOPE = {"regions": ["四川省"], "sections": ["1", "4"], "breakdown": False}  # 4 子节可并行
_CFG = r"E:\WorkSpace\SmartCroplandAnalytics\backend\config.yaml"
PARALLELISM = (("seq", 1), ("swarm", 4))


def _set_dsn() -> None:
    db = yaml.safe_load(open(_CFG, encoding="utf-8"))["database"]["main"]
    os.environ["CROPLAND_DSN"] = (
        f"postgresql://{db['user']}:{db['password']}@{db['host']}:{db['port']}/{db['name']}"
    )


def _run(tag: str, ws: str, parallel: int) -> tuple[float, int, int, int]:
    shutil.rmtree(ws, ignore_errors=True)
    rows: list[dict] = []

    def on_event(kind: str, a: dict) -> None:
        if kind == "section_done":
            rows.append(a)

    t0 = time.perf_counter()
    run_brief(PLUGIN, MODEL, ws, scope=SCOPE, verifier=None, guardrail=True,
              on_event=on_event, parallel=parallel)
    dt = time.perf_counter() - t0
    ung = sum(int(r.get("ungrounded") or 0) for r in rows)
    chars = sum(int(r.get("wc") or 0) for r in rows)
    print(f"[{tag}] parallel={parallel}  墙钟={dt:.1f}s  子节={len(rows)}  未着地数字={ung}  字数={chars}")
    return dt, ung, chars, len(rows)


def main() -> None:
    load_dotenv(".env")
    _set_dsn()
    print("=== Exp C1 并行分解：顺序 vs 并行 ===")
    res = {tag: _run(tag, f".cache/c1_{tag}", par) for tag, par in PARALLELISM}
    print("\n========== C1 对照 ==========")
    for tag, _ in PARALLELISM:
        dt, ung, chars, n = res[tag]
        print(f"{tag}: 墙钟={dt:.1f}s  未着地={ung}  字数={chars}  子节={n}")
    s, p = res["seq"][0], res["swarm"][0]
    if p > 0:
        print(f"\n加速比 ≈ {s / p:.2f}×   保真差(并行-顺序)={res['swarm'][1] - res['seq'][1]}")


if __name__ == "__main__":
    main()
