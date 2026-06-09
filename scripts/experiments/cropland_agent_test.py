"""对话 demo：自然语言意图 → 拉起 cropland skill → 按 scope 执行 → 诚实无数据。

  PYTHONUTF8=1 CROPLAND_DSN="host=... dbname=smart_cropland_analytics user=... password=..." \
    uv run --with "psycopg[binary]" python scripts/experiments/cropland_agent_test.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from dotenv import load_dotenv  # noqa: E402

from agentic_studio.infra.data import MetricStore  # noqa: E402
from agentic_studio.workflows.cropland_agent import build_brief_agent  # noqa: E402

PLUGIN = "agentic_studio/skills/cropland-spatiotemporal"
WORKSPACE = ".cache/cropland_agent"
MODEL = "deepseek:deepseek-chat"
DSN = os.environ.get("CROPLAND_DSN", "")


def say(agent, cfg, msg: str) -> None:
    print(f"\n{'='*70}\n>>> 用户：{msg}\n{'-'*70}")
    out = agent.invoke({"messages": [("user", msg)]}, config=cfg)
    for m in out["messages"]:
        for tc in getattr(m, "tool_calls", None) or []:
            print(f"  [调用工具] {tc['name']}({tc['args']})")
        if type(m).__name__ == "ToolMessage":
            print(f"  [工具返回] {str(m.content)[:300]}")
    final = out["messages"][-1]
    print(f"<<< 助手：{getattr(final, 'content', '')}")


def main() -> None:
    load_dotenv()
    if not DSN:
        sys.exit("请设置 CROPLAND_DSN 环境变量")
    store = MetricStore(DSN)
    agent = build_brief_agent(PLUGIN, store, MODEL, WORKSPACE)
    cfg = {"configurable": {"thread_id": "demo-1"}}

    # 轮1：自然语言 → 解析 scope（成都市 / 2020-2023 / 数量+结构）→ 执行
    say(agent, cfg, "帮我写一份成都市2020到2023年耕地数量变化和结构变化的简报")
    # 轮2：区县 → 诚实无数据
    say(agent, cfg, "那巴中市恩阳区的耕地情况能一起做吗？")
    store.close()


if __name__ == "__main__":
    main()
