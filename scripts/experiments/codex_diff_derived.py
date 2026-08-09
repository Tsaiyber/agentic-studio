"""决定性实验·派生计算：'Codex 式 LLM 自己算' vs '我们确定性计算'。
给 LLM 各市 4 指标的 2019/2024 值，让它算"变化率% = (2024-2019)/2019×100，2位小数"。
转写(codex_diff_table)LLM 已证 0 错；这里测**算术派生**——除法在规模下是否出错。
我们的 renderer 是确定性计算 → 恒 0 错。DSN 派生·打码·口令不打印。

跑法：PYTHONUTF8=1 .venv/Scripts/python.exe scripts/experiments/codex_diff_derived.py
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import psycopg  # noqa: E402
import yaml  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

from agentic_studio.infra.llm import get_chat_model  # noqa: E402

_CFG = r"E:\WorkSpace\SmartCroplandAnalytics\backend\config.yaml"
MODEL = "deepseek:deepseek-v4-flash"
INDS = [("FARMLAND_AREA", "耕地面积"), ("PADDY_FIELD_AREA", "水田面积"),
        ("IRRIGATED_LAND_AREA", "水浇地面积"), ("DRY_LAND_AREA", "旱地面积")]
SCALES = [3, 6, 12, 21]


def _dsn() -> str:
    db = yaml.safe_load(open(_CFG, encoding="utf-8"))["database"]["main"]
    return f"postgresql://{db['user']}:{db['password']}@{db['host']}:{db['port']}/{db['name']}"


def run_scale(conn, cities: list[str]) -> tuple[int, int]:
    codes = [c for c, _ in INDS]
    with conn.cursor() as cur:
        cur.execute(
            "select region_name, indicator_code, year, value from vw_region_time_indicator_raw "
            "where region_name=any(%s) and indicator_code=any(%s) and year=any(%s)",
            (cities, codes, [2019, 2024]),
        )
        v = {(r[0], r[1], int(r[2])): float(r[3]) for r in cur.fetchall()}
    # 确定性真值：变化率%
    truth = {}
    recs = []
    for city in cities:
        for code, nm in INDS:
            a, b = v.get((city, code, 2019)), v.get((city, code, 2024))
            if a and b:
                truth[(city, code)] = round((b - a) / a * 100, 2)
                recs.append(f"{city} | {nm} | 2019={round(a, 2)} | 2024={round(b, 2)}")
    header = "| 城市 | " + " | ".join(f"{nm}变化率%" for _, nm in INDS) + " |"
    prompt = (
        "下面是各市耕地指标 2019 与 2024 年的值。请算每个指标的**变化率%** = (2024-2019)/2019×100，"
        "保留2位小数，整理成 markdown 表格，列顺序：\n" + header + "\n只输出表格。\n\n数据：\n"
        + "\n".join(recs)
    )
    out = get_chat_model(MODEL, temperature=0.0).invoke(prompt).content
    errors, scored = 0, 0
    cols = [c for c, _ in INDS]
    for line in out.splitlines():
        s = line.strip()
        if not s.startswith("|"):
            continue
        parts = [p.strip() for p in s.strip("|").split("|")]
        city = parts[0]
        if city not in cities or len(parts) < 1 + len(cols):
            continue
        for i, code in enumerate(cols):
            t = truth.get((city, code))
            if t is None:
                continue
            scored += 1
            m = re.search(r"-?\d+\.?\d*", parts[1 + i].replace(",", "").replace("%", ""))
            if not m or abs(float(m.group()) - t) > 0.1:  # 容差 0.1 个百分点
                errors += 1
    return len(truth), errors + max(0, len(truth) - scored)


def main() -> None:
    load_dotenv(".env")
    with psycopg.connect(_dsn(), connect_timeout=8) as conn:
        with conn.cursor() as cur:
            cur.execute("select name from region where level='city' order by name")
            all_cities = [r[0] for r in cur.fetchall()]
        print("=== 派生计算：Codex式LLM自己算变化率% vs 我们确定性计算 ===")
        print("规模 | 派生值(单元格) | LLM(Codex式)算错 | LLM错误率 | 我们(确定性)")
        for n in SCALES:
            tot, err = run_scale(conn, all_cities[:n])
            print(f"{n}城市×4 | {tot} | {err} | {err / tot * 100:.1f}% | 0 (确定性计算)", flush=True)


if __name__ == "__main__":
    main()
