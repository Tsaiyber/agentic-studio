"""决定性实验：'Codex 式 LLM 自己拼表' vs '我们确定性渲染器'，随表规模看抄写错误。
LLM 从打乱的数据记录拼一张 N 城市×4指标×2年 的对比表；表越大、转写单元格越多 → 抄错越多。
我们的确定性渲染器数据直出 → 恒 0 错（按构造）。量化"Codex 缺确定性表格"在高复杂度的代价。
DSN 派生·打码·口令不打印。

跑法：PYTHONUTF8=1 .venv/Scripts/python.exe scripts/experiments/codex_diff_table.py
"""

from __future__ import annotations

import os
import random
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
YEARS = [2019, 2024]
COLS = [(code, y) for code, _ in INDS for y in YEARS]  # 8 值列
SCALES = [3, 6, 12, 21]
random.seed(7)


def _dsn() -> str:
    db = yaml.safe_load(open(_CFG, encoding="utf-8"))["database"]["main"]
    return f"postgresql://{db['user']}:{db['password']}@{db['host']}:{db['port']}/{db['name']}"


def _truth(conn, cities: list[str]) -> dict:
    codes = [c for c, _ in INDS]
    with conn.cursor() as cur:
        cur.execute(
            "select region_name, indicator_code, year, value from vw_region_time_indicator_raw "
            "where region_name = any(%s) and indicator_code = any(%s) and year = any(%s)",
            (cities, codes, YEARS),
        )
        return {(r[0], r[1], int(r[2])): round(float(r[3]), 2) for r in cur.fetchall()}


def run_scale(conn, cities: list[str]) -> tuple[int, int, int]:
    truth = _truth(conn, cities)
    recs = [f"{city} | {nm} | {y}年 | {truth[(city, code, y)]}"
            for city in cities for code, nm in INDS for y in YEARS if (city, code, y) in truth]
    random.shuffle(recs)
    header = "| 城市 | " + " | ".join(f"{nm}{y}" for _, nm in INDS for y in YEARS) + " |"
    prompt = (
        "下面是各市耕地指标数据记录（已打乱顺序）。请整理成一个 markdown 表格，严格按下列列顺序，"
        "数值**原样照抄**（保留2位小数）：\n" + header + "\n"
        "要求：每个城市一行；数值必须来自记录、不要自己算或编；只输出表格。\n\n"
        "记录（城市 | 指标 | 年份 | 值）：\n" + "\n".join(recs)
    )
    out = get_chat_model(MODEL, temperature=0.0).invoke(prompt).content
    errors, scored = 0, 0
    for line in out.splitlines():
        s = line.strip()
        if not s.startswith("|"):
            continue
        parts = [p.strip() for p in s.strip("|").split("|")]
        city = parts[0]
        if city not in cities or len(parts) < 1 + len(COLS):
            continue
        for i, (code, y) in enumerate(COLS):
            t = truth.get((city, code, y))
            if t is None:
                continue
            scored += 1
            m = re.search(r"-?\d+\.?\d*", parts[1 + i].replace(",", ""))
            if not m or abs(float(m.group()) - t) > 0.05:
                errors += 1
    missing = len(truth) - scored  # 没拼出来的单元格也算错
    return len(truth), errors + max(0, missing), scored


def main() -> None:
    load_dotenv(".env")
    dsn = _dsn()
    with psycopg.connect(dsn, connect_timeout=8) as conn:
        with conn.cursor() as cur:
            cur.execute("select name from region where level='city' order by name")
            all_cities = [r[0] for r in cur.fetchall()]
        print("=== Codex式LLM拼表 vs 我们确定性渲染（错误率 vs 表规模）===")
        print("规模 | 真值单元格 | LLM(Codex式)错误 | LLM错误率 | 我们(确定性)")
        for n in SCALES:
            cities = all_cities[:n]
            tot, err, scored = run_scale(conn, cities)
            print(f"{n}城市×8 | {tot} | {err} | {err / tot * 100:.1f}% | 0 (数据直出)", flush=True)


if __name__ == "__main__":
    main()
