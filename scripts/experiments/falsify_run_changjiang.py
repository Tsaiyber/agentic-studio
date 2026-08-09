"""E3 phase-2 第三领域 ablation：长江水利史 md 长文（用户语料），护栏 ON vs OFF。

设计同 corpus 版（research-once-write-twice，完美隔离护栏）。MdNodeSearcher 首次会全量 embed
（16MB、13 本大书 → 千级节点，~数分钟），之后按 tag 缓存 md_changjiang_*.npz。选数字密集的
水利工程/水文章节，看护栏在历史长文里是否被触发（预期：内容依赖，可能 inconclusive）。

跑法：PYTHONUTF8=1 .venv/Scripts/python.exe scripts/experiments/falsify_run_changjiang.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except Exception:
        pass

from dotenv import load_dotenv  # noqa: E402

from agentic_studio.eval import (  # noqa: E402
    falsification_verdict,
    metrics_from_artifacts,
    render_comparison,
)
from agentic_studio.infra.research.loop import run_research_scope  # noqa: E402
from agentic_studio.infra.research.md_corpus import MdNodeSearcher  # noqa: E402
from agentic_studio.infra.research.verify import Verifier  # noqa: E402
from agentic_studio.infra.writing import write_section  # noqa: E402

# 全量 16MB 语料 fresh embed 在本机内存受限（~2h、thrashing）；改子集到单本最数字密集的书
# 《长江流域的水坝和船闸》(0.57MB) —— 水坝/船闸工程参数（坝高/库容/尺寸/通过量）最可能触发数字护栏。
DOCS = "E:/WorkSpace/heritage/长江/长江水利/md/长江流域的水坝和船闸"
MODEL = "deepseek:deepseek-v4-flash"

SECTIONS = [
    {"id": "1", "title": "长江流域代表性水坝的规模与技术参数",
     "content": "梳理长江流域代表性水坝的可量化参数——坝高、库容、装机容量、建成年份等具体数据",
     "key_question": "长江流域水坝有哪些可量化参数（坝高/库容/装机/年份）？",
     "word_count": 600},
    {"id": "2", "title": "长江流域船闸的尺度与通过能力",
     "content": "梳理长江流域船闸的可量化参数——闸室尺寸、设计水头、年通过量等具体数据",
     "key_question": "长江流域船闸有哪些可量化参数（尺寸/水头/通过量）？",
     "word_count": 600},
]


def main() -> None:
    load_dotenv(".env")
    print("加载《长江流域的水坝和船闸》md（首次 embed，单本约 1-2 分钟）…")
    searcher = MdNodeSearcher(DOCS, tag="cj_dam")
    verifier = Verifier(MODEL)
    print(f"节点 {len(searcher.ids)}（节级、全文）。\n")

    acc = {"full": {"sections": [], "items": [], "ung": 0, "rep": 0},
           "ablate": {"sections": [], "items": [], "ung": 0, "rep": 0}}

    for sec in SECTIONS:
        sid = sec["id"]
        scope = f"{sec['title']}：{sec['content']}（key_question: {sec['key_question']}）"
        print(f"=== 研究一次 [{sid}] {sec['title']} ===")
        wm = run_research_scope(scope, searcher, verifier, MODEL)
        evidence = [
            {"id": nid, "title": wm.doc_store[nid].title,
             "text": wm.doc_store[nid].full_text,
             "importance": wm.curated_importance.get(nid, "fair")}
            for nid in wm.curated_ids if nid in wm.doc_store and wm.doc_store[nid].full_text
        ]
        print(f"  证据 ×{len(evidence)}；同证据写两遍（护栏 ON/OFF）")
        for tag, guard in (("full", True), ("ablate", False)):
            text, items, stats = write_section(
                sec, evidence, MODEL, verifier=None, guardrail=guard,
            )
            ung, rep = stats.get("ungrounded_numbers", 0), stats.get("repair_rounds", 0)
            acc[tag]["sections"].append({"id": sid, "status": "ok", "text": text})
            acc[tag]["items"].extend(it.model_dump() for it in items)
            acc[tag]["ung"] += ung
            acc[tag]["rep"] += rep
            print(f"    [{tag}] guard={guard}  {stats.get('word_count')}字  "
                  f"ungrounded={ung}  repairs={rep}")

    runs = []
    for tag in ("full", "ablate"):
        bs = {"label": tag, "run": {"model": MODEL}, "sections": acc[tag]["sections"]}
        runs.append(metrics_from_artifacts(bs, acc[tag]["items"], label=tag))

    fu, fr = acc["full"]["ung"], acc["full"]["rep"]
    au, ar = acc["ablate"]["ung"], acc["ablate"]["rep"]
    print("\n========== E3 phase-2 第三领域（长江水利史 md）对照 ==========")
    print(render_comparison(runs))
    print("\n--- 精确计数（write_section stats）---")
    print(f"full   : ungrounded={fu}  repairs={fr}  (repairs>0=护栏触发)")
    print(f"ablate : ungrounded={au}  repairs={ar}")
    print()
    print(falsification_verdict(runs, "full"))


if __name__ == "__main__":
    main()
