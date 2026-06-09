"""端到端：耕地时空演变 plugin → grounded-write 简报（按大纲、基于 DB、安全取数）。

跑法（需 DEEPSEEK_API_KEY、psycopg、可达的 smart_cropland_analytics 库）：
  PYTHONUTF8=1 uv run --with "psycopg[binary]" python scripts/experiments/cropland_brief_test.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from dotenv import load_dotenv  # noqa: E402

from agentic_studio.infra.data import MetricStore  # noqa: E402
from agentic_studio.infra.research.verify import Verifier  # noqa: E402
from agentic_studio.workflows.grounded_brief import run_brief  # noqa: E402

PLUGIN = "agentic_studio/skills/cropland-spatiotemporal"
WORKSPACE = ".cache/cropland_brief"
MODEL = "deepseek:deepseek-chat"
# DB 连接串经 env 注入（不硬编码密码）：
#   CROPLAND_DSN="host=localhost port=5432 dbname=smart_cropland_analytics user=postgres password=..."
DSN = os.environ.get("CROPLAND_DSN", "")


def main() -> None:
    load_dotenv()
    if not DSN:
        sys.exit("请设置 CROPLAND_DSN 环境变量（host=... dbname=smart_cropland_analytics user=... password=...）")
    store = MetricStore(DSN)
    print(f"MetricStore 就绪：{len(store.indicators())} 指标，年份 {store.years()}\n")
    verifier = Verifier(MODEL)  # in-loop 保真：核对正文数字是否真被 DB 证据支持

    def on_event(kind: str, a: dict) -> None:
        if kind == "section":
            print(f"[节] {a['id']} {a['title']}  证据×{a['evidence']}")
        elif kind == "section_done":
            print(f"   ✓ {a['id']}  {a.get('wc')}字  悬空引用={a.get('dangling')}")
        elif kind == "W:verify":
            print(f"     verify[{a.get('verdict')}] {a.get('claim','')}")

    res = run_brief(PLUGIN, store, MODEL, WORKSPACE, verifier=verifier, on_event=on_event)
    store.close()
    print("\n===== 完成 =====")
    print(res)
    mp = Path(res["manuscript_path"])
    print(f"\n----- {mp}（前 60 行）-----")
    print("\n".join(mp.read_text(encoding="utf-8").splitlines()[:60]))


if __name__ == "__main__":
    main()
