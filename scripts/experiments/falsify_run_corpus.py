"""E3 phase-2 跨领域 ablation：corpus 路径（堰塞湖洪水预测语料）护栏 ON vs OFF。

设计比 cropland 更紧：每节**研究一次**得到固定证据，再用同一份证据 write_section **两遍**
（guardrail ON/OFF），故除护栏外完全相同——完美隔离确定性自纠护栏的因果作用。verifier 仅用于
研究子环（两条共享、不变量），write_section 的 verifier 关闭以单测护栏。

跑法（需 DEEPSEEK_API_KEY + embed extra/bge-m3；语料缓存 research_corpus.npz 已存在 → 不重算）：
  PYTHONUTF8=1 .venv/Scripts/python.exe scripts/experiments/falsify_run_corpus.py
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
from agentic_studio.infra.research.search import CorpusSearcher  # noqa: E402
from agentic_studio.infra.research.verify import Verifier  # noqa: E402
from agentic_studio.infra.writing import write_section  # noqa: E402

CARDS = "E:/WorkSpace/堰塞湖基金-专著/洪水预测篇/index/cards.json"
ABSTRACTS = "E:/WorkSpace/堰塞湖基金-专著/洪水预测篇/index/abstracts.json"
CACHE = ".cache/embed/research_corpus.npz"
MODEL = "deepseek:deepseek-v4-flash"

SECTIONS = [
    {"id": "3.2", "title": "堰塞体溃决机理物理试验",
     "content": "从库容、背水面坡度、筑坝材料级配等参数阐述其对溃口流量过程与溃决历时的影响",
     "key_question": "库容、坡度、级配如何影响溃口峰值流量与溃决历时？", "word_count": 600},
    {"id": "3.3", "title": "人工干预下堰塞湖溃决过程与效果",
     "content": "开挖引流槽断面与纵剖面型式、石笼串与防护网等防护措施对溃决过程与峰值流量的影响",
     "key_question": "引流槽与防护措施如何改变溃决过程与峰值流量？", "word_count": 600},
]


def main() -> None:
    load_dotenv(".env")
    print("加载洪水预测语料 + 矩阵（缓存）…")
    searcher = CorpusSearcher(CARDS, ABSTRACTS, embed_cache=CACHE)
    verifier = Verifier(MODEL)  # 仅研究子环用，两条共享、不变量
    print(f"语料 {len(searcher.ids)} 节点。\n")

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
            wc = stats.get("word_count")
            acc[tag]["sections"].append({"id": sid, "status": "ok", "text": text})
            acc[tag]["items"].extend(it.model_dump() for it in items)
            acc[tag]["ung"] += ung
            acc[tag]["rep"] += rep
            print(f"    [{tag}] guard={guard}  {wc}字  ungrounded={ung}  repairs={rep}")

    runs = []
    for tag in ("full", "ablate"):
        bs = {"label": tag, "run": {"model": MODEL}, "sections": acc[tag]["sections"]}
        runs.append(metrics_from_artifacts(bs, acc[tag]["items"], label=tag))

    print("\n========== E3 phase-2 跨领域（洪水预测 corpus）对照 ==========")
    print(render_comparison(runs))
    fu, fr = acc["full"]["ung"], acc["full"]["rep"]
    au, ar = acc["ablate"]["ung"], acc["ablate"]["rep"]
    print("\n--- 精确计数（来自 write_section stats）---")
    print(f"full   : ungrounded={fu}  repairs={fr}  (repairs>0=护栏触发)")
    print(f"ablate : ungrounded={au}  repairs={ar}")
    print()
    print(falsification_verdict(runs, "full"))


if __name__ == "__main__":
    main()
