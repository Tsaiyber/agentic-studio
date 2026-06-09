"""统一 workspace demo：DeepAgentsSession（Mirage VFS）+ cropland skill + 安全 DB 取数。

对话生成简报 → 产出落 VFS /manuscript.md、/evidence/ → agent 经 VFS 文件工具读产物再汇报。
参考文档目录挂只读 /corpus（"参考文档/md/txt 入统一 workspace"）。

  PYTHONUTF8=1 CROPLAND_DSN="host=... dbname=smart_cropland_analytics user=... password=..." \
    uv run --with "psycopg[binary]" python scripts/experiments/cropland_session_test.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from dotenv import load_dotenv  # noqa: E402

from agentic_studio.infra.data import MetricStore  # noqa: E402
from agentic_studio.workflows.cropland_agent import build_brief_session  # noqa: E402

PLUGIN = "agentic_studio/skills/cropland-spatiotemporal"
WORKSPACE = str(Path.cwd() / ".cache" / "cropland_session")
CORPUS = "E:/WorkSpace/SmartCroplandAnalytics/deepresearch/test_docs"
MODEL = "deepseek:deepseek-chat"
DSN = os.environ.get("CROPLAND_DSN", "")


def stream(sess, msg: str) -> None:
    print(f"\n{'='*70}\n>>> 用户：{msg}\n{'-'*70}")
    for ev in sess.prompt(msg):
        if ev.type == "text_delta":
            print(ev.text, end="", flush=True)
        elif ev.type == "tool_start":
            print(f"\n  [工具→ {ev.tool_name}]")
        elif ev.type == "tool_end":
            print(f"  [工具← {ev.tool_name} {'ERR' if ev.is_error else 'ok'}]")
        elif ev.type == "error":
            print(f"\n  [x] {ev.text}")
        elif ev.type == "agent_end":
            print()


def main() -> None:
    load_dotenv()
    if not DSN:
        sys.exit("请设置 CROPLAND_DSN 环境变量")
    store = MetricStore(DSN)
    sess = build_brief_session(PLUGIN, store, MODEL, WORKSPACE, corpus_dir=CORPUS, session_id="cs-demo")
    print(f"统一 workspace：{WORKSPACE}（/ = 产物；/skills = 技能；/corpus = 参考文档）")
    try:
        stream(sess, "先 ls 一下工作区和 /corpus 看看有什么")
        stream(sess, "帮我写成都市2020到2023年耕地数量变化和结构变化的简报，写好后读 /manuscript.md 把要点讲给我")
    finally:
        sess.close()
        store.close()
    # 证明产物落在统一 workspace
    print(f"\n===== workspace 落盘 =====")
    for p in sorted(Path(WORKSPACE).rglob("*")):
        if p.is_file():
            print("  ", p.relative_to(WORKSPACE))


if __name__ == "__main__":
    main()
