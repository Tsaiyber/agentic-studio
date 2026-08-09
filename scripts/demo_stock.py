"""能力演示：一句话需求 → agent 自主完成一份**数字可核验**的股票简报。

演示的不是"能聊股票"，是这条链路：**真实数据 → 确定性计算 → 确定性出图 → 可核验交付**。
跑完脚本会**独立复算一遍**每个数字（自己重拉行情、不看 agent 的脚本），逐项比对 agent 写进
报告的值——数字对不上就红。这正是本项目的主张：交付物里的每个数字都能回溯到源，而不是
"模型说得挺像"。

一个回合里 agent 会自主编排：
  run_python   装 yfinance、拉真实日线、算涨跌幅/波动率/均线（会话私有 .venv，真联网）
  web_search   检索近期关键新闻并留下来源链接（免费 jina，无需 key）
  render_chart 写 plotly 代码 → 执行产出 figure（数据直出，不经 LLM 复述）
  write_file   汇总成 report.md

用法：
  uv run python scripts/demo_stock.py                       # 默认 NVDA
  uv run python scripts/demo_stock.py --ticker AAPL --months 12
  uv run python scripts/demo_stock.py -m deepseek:deepseek-v4-flash   # 更省钱（质量略降）

注意：
- 真实 API 调用 + 真实联网，会产生费用（v4-pro 一次约 $0.05–0.15）。
- 默认把预算闸 `AS_MAX_STEPS` 抬到 120：这个任务要十几轮工具往返，默认 60 会被拦住
  （拦住本身是对的——那是防跑飞的围栏，不是 bug）。用 `--max-steps` 调整。
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from dotenv import load_dotenv
from rich.console import Console

# markup=False 防工具参数里的 '[' 被 rich 当标记吃掉；soft_wrap 防流式增量被硬折行。
CON = Console(soft_wrap=True, highlight=False, markup=False)
ARG_PREVIEW = 240  # 工具参数预览上限：整段 python 代码会刷屏，截到看得清意图即可

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
load_dotenv(REPO / ".env")

from agentic_studio.infra.providers import catalog  # noqa: E402
from agentic_studio.infra.web import resolve_provider, web_ready  # noqa: E402
from agentic_studio.session import build_chat_session  # noqa: E402

# agent 必须把这些键写进 metrics.json —— 复算脚本按同一份契约逐项核对
METRIC_KEYS = (
    "start_date", "end_date", "trading_days", "start_price", "end_price", "pct_change",
    "max_close", "max_close_date", "min_close", "min_close_date",
    "annual_volatility", "latest_ma20", "latest_ma60",
)

PROMPT = """分析 {ticker} 最近 {months} 个月的股价表现，产出一份可交付的简报。共 4 步，按顺序做完。

**第 1 步（一次 run_python 做完，别拆成多次试错）**：装 yfinance，拉 {ticker} 最近 {months}
个月真实日线，算出全部指标，然后**把这份 JSON 直接 print 出来**（单行 print，不要写文件）。

取数口径**必须完全照抄这一行**（跑完会有独立复算逐项核对，口径不一致会被判成数字不符）：
```python
df = yf.download("{ticker}", period="{months}mo", auto_adjust=True, progress=False)
if isinstance(df.columns, pd.MultiIndex):
    df.columns = [c[0] for c in df.columns]
close = df["Close"].dropna()
```
键名必须完全是：start_date, end_date, trading_days, start_price, end_price, pct_change,
max_close, max_close_date, min_close, min_close_date, annual_volatility, latest_ma20,
latest_ma60（日期为 YYYY-MM-DD 字符串；价格 `round(x, 2)`；pct_change 为百分数如 30.46；
annual_volatility = `round(close.pct_change().dropna().std() * np.sqrt(252), 4)`；
均线为 `close.rolling(20|60).mean().dropna().iloc[-1]`，同样 round 到 2 位）。

**第 2 步**：用 `write_file` 工具把第 1 步 print 出来的那份 JSON **原样**写进 `metrics.json`。
必须用 write_file 落盘（run_python 是真实子进程，写的路径不在会话工作区里）。

{news_step}
**第 4 步**：render_chart 画收盘价走势图并叠加 20 日均线。

**第 5 步（必须做，这是交付物）**：write_file 写 `report.md`，包含指标表格、风险指标、
{news_in_report}技术面简析。**每个数字都取自 `metrics.json`，一个都不许凭记忆写。**

最后请如实汇报你实际完成了哪几步——没做成的直接说没做成，不要写成做完了。"""

NEWS_STEP = """**第 3 步**：web_search 检索最近影响 {ticker} 的关键新闻，取 2-3 条，
记下标题、日期、来源链接。搜到就够了，**不要**再逐条 web_read 抓全文。
"""
NO_NEWS_STEP = """**第 3 步**：跳过（本次未配置联网检索的 key，没有 web 工具可用）。不要尝试联网。
"""

# 复算脚本：在会话自己的 .venv 里跑（yfinance 等依赖 agent 已装好），重新拉一次行情
VERIFY_SRC = '''
import json, sys
import numpy as np, pandas as pd, yfinance as yf

claimed = json.load(open(sys.argv[1], encoding="utf-8"))
raw = yf.download(sys.argv[2], start=claimed["start_date"], end=sys.argv[3], auto_adjust=True)
if isinstance(raw.columns, pd.MultiIndex):
    raw.columns = [c[0] for c in raw.columns]
close = raw["Close"]
mine = {
    "trading_days": len(close),
    "start_price": round(float(close.iloc[0]), 2),
    "end_price": round(float(close.iloc[-1]), 2),
    "pct_change": round((float(close.iloc[-1]) / float(close.iloc[0]) - 1) * 100, 2),
    "max_close": round(float(close.max()), 2),
    "max_close_date": close.idxmax().strftime("%Y-%m-%d"),
    "min_close": round(float(close.min()), 2),
    "min_close_date": close.idxmin().strftime("%Y-%m-%d"),
    "annual_volatility": round(float(close.pct_change().dropna().std()) * np.sqrt(252), 4),
    "latest_ma20": round(float(close.rolling(20).mean().dropna().iloc[-1]), 2),
    "latest_ma60": round(float(close.rolling(60).mean().dropna().iloc[-1]), 2),
}
print(json.dumps(mine))
'''


def _run_turn(ws: str, model: str, prompt: str, *, web: bool) -> dict:
    """跑一个回合，把**思考**与**工具调用（含参数）**实时打出来——演示价值就在过程可见。"""
    sess = build_chat_session(
        ws, model, skills_root=str(REPO / "agentic_studio" / "skills"),
        capabilities=["python-exec", "plotting", "memory"],
        session_id="demo-stock", enable_web=web,
    )
    stats: dict = {"tools": 0, "reasoning": 0, "cost": {}, "error": "", "clean": False}
    thinking = False   # 是否正处在一段思考里
    shown = 0          # 本次工具调用已打印的参数字符数
    try:
        for ev in sess.prompt(prompt):
            if ev.type == "reasoning_delta":
                stats["reasoning"] += 1
                if not thinking:
                    CON.print("\n  💭 ", style="dim", end="")
                    thinking = True
                CON.print(ev.text.replace("\n", "\n     "), style="dim", end="")
                continue
            if thinking:
                print()
                thinking = False
            if ev.type == "tool_start":
                stats["tools"] += 1
                shown = 0
                CON.print(f"\n  [{stats['tools']:>2}] 🔧 {ev.tool_name}  ",
                          style="bold cyan", end="")
            elif ev.type == "tool_args":
                if shown < ARG_PREVIEW:
                    chunk = ev.text[: ARG_PREVIEW - shown]
                    CON.print(chunk.replace("\n", " "), style="dim", end="")
                    shown += len(chunk)
                    if shown >= ARG_PREVIEW:
                        CON.print(" …", style="dim", end="")
            elif ev.type == "tool_end":
                CON.print(f"\n       {'✗ 出错' if ev.is_error else '✓ 完成'}",
                          style="red" if ev.is_error else "green")
            elif ev.type == "text_delta":
                print(ev.text, end="", flush=True)
            elif ev.type == "usage":
                stats["cost"] = ev.data or {}
            elif ev.type == "agent_end":
                stats["clean"] = True
            elif ev.type == "error":
                stats["error"] = ev.text
                CON.print(f"\n  ⚠ {ev.text}", style="red")
    finally:
        sess.close()
    return stats


def _verify(ws: Path, ticker: str, end: str) -> int:
    """独立复算：自己重拉行情，逐项核对 agent 写进 metrics.json 的数字。"""
    metrics = ws / "metrics.json"
    if not metrics.is_file():
        print("  ✗ agent 没有产出 metrics.json —— 无法核验（提示词契约未被遵守）")
        return 1
    claimed = json.loads(metrics.read_text(encoding="utf-8"))
    missing = [k for k in METRIC_KEYS if k not in claimed]
    if missing:
        print(f"  ✗ metrics.json 缺键：{missing}")
        return 1

    pybin = ws / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not pybin.exists():
        print("  ✗ 会话 .venv 不存在（agent 没跑过 run_python？）")
        return 1
    vpath = ws / "_scripts" / "_verify_independent.py"
    vpath.parent.mkdir(exist_ok=True)
    vpath.write_text(VERIFY_SRC, encoding="utf-8")
    r = subprocess.run([str(pybin), str(vpath), str(metrics), ticker, end],
                       capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        print(f"  ✗ 复算脚本失败：{(r.stderr or '')[-500:]}")
        return 1
    mine = json.loads(r.stdout.strip().splitlines()[-1])

    print(f"  {'字段':<20}{'报告值':>14}{'独立复算':>14}   结论")
    bad = 0
    for k, v in mine.items():
        c = claimed.get(k)
        ok = c == v
        bad += not ok
        print(f"  {k:<20}{str(c):>14}{str(v):>14}   {'一致' if ok else '❌ 不符'}")
    print(f"\n  数字护栏：{len(mine) - bad}/{len(mine)} 项与独立复算一致")
    if bad:
        # 价格类字段整体小幅偏移，多半是取数口径不同（复权与否）而非编造——提示排查方向，
        # 别让一次误报把"数字不可信"的结论坐实了。
        print("  提示：若偏差都很小且方向一致，多半是取数口径不一致（如 auto_adjust 复权与否），"
              "先看 _scripts/ 里 agent 实际跑的脚本再下结论。")
    return 1 if bad else 0


def main() -> int:
    ap = argparse.ArgumentParser(description="股票简报能力演示（真实 API + 联网，会产生费用）")
    ap.add_argument("--ticker", default="NVDA")
    ap.add_argument("--months", type=int, default=6)
    ap.add_argument("-m", "--model", default="deepseek:deepseek-v4-pro")
    ap.add_argument("-w", "--workspace", default="")
    ap.add_argument("--max-steps", type=int, default=200,
                    help="预算闸 AS_MAX_STEPS；这个任务要十几轮工具往返，默认 60 会被拦")
    ap.add_argument("--effort", default=None,
                    help="思考深度（low/high/max，或 off 关思考）；不传=用目录默认")
    ap.add_argument("--skip-verify", action="store_true", help="只跑演示，不做独立复算")
    args = ap.parse_args()

    info = catalog.get(args.model)
    if info and not os.environ.get(info.auth_env):
        print(f"[跳过] {args.model} 需要 {info.auth_env}，.env 里没有")
        return 0
    os.environ["AS_MAX_STEPS"] = str(args.max_steps)
    if args.effort is not None:
        os.environ["AS_EFFORT"] = args.effort

    base = os.environ.get("AS_WORKSPACE_ROOT") or str(REPO / ".workspaces")
    ws = Path(args.workspace or Path(base) / f"demo-stock-{args.ticker.lower()}")

    web = web_ready()
    web_note = f"联网检索={resolve_provider()}" if web else "联网检索=不可用（无 key，跳过新闻步）"
    print(f"标的 = {args.ticker}   区间 = 近 {args.months} 个月   模型 = {args.model}")
    print(f"能力 = python-exec, plotting, memory   {web_note}   预算闸 = {args.max_steps} 步")
    print(f"工作区 = {ws}\n{'─' * 78}")

    prompt = PROMPT.format(
        ticker=args.ticker, months=args.months,
        news_step=(NEWS_STEP if web else NO_NEWS_STEP).format(ticker=args.ticker),
        news_in_report="新闻要点（带来源链接）、" if web else "",
    )
    stats = _run_turn(str(ws), args.model, prompt, web=web)

    print(f"\n{'─' * 78}\n产出：")
    for p in sorted(ws.rglob("*")):
        if p.is_file() and ".venv" not in p.parts and not p.name.startswith("."):
            print(f"  {p.relative_to(ws).as_posix():<44} {p.stat().st_size:>9,} B")
    cost = stats["cost"]
    tok = f"{cost.get('input', '?')}/{cost.get('output', '?')} tok"
    print(f"\n回合统计：工具调用 {stats['tools']} 次 · 思考分片 {stats['reasoning']} · "
          f"用量 {tok} · 成本 ${cost.get('cost', '?')}")

    failed = 0
    if not stats["clean"]:
        hint = "（试试 --max-steps 更大，或换 -m deepseek:deepseek-v4-flash）" \
            if "Recursion" in stats["error"] else ""
        print(f"  ✗ 回合未干净收尾：{stats['error'][:120]}{hint}")
        failed += 1
    if not (ws / "report.md").is_file():
        print("  ✗ 交付物 report.md 未产出")
        failed += 1

    if args.skip_verify:
        return 1 if failed else 0
    print(f"\n{'─' * 78}\n独立复算（自己重拉行情，不看 agent 的脚本）：")
    from datetime import date

    return 1 if (_verify(ws, args.ticker, date.today().isoformat()) or failed) else 0


if __name__ == "__main__":
    raise SystemExit(main())
