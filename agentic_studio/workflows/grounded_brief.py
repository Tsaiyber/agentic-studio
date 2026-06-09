"""grounded-brief —— 按「领域 plugin」做有据简报写作（grounded-write 能力的一个驱动器）。

通用：消费一个 plugin（skill-set 目录：outline.yaml + style.md），数据经安全中介 MetricStore
取得（具名只读查询 → 带出处证据），逐节 grounded 撰写，装配为带数据来源的简报。

领域无关：耕地时空演变只是 outline.yaml/style.md 的内容；换 plugin 即换领域。
agent 不写 SQL——取数全在 MetricStore 白名单查询内（见 infra/data/metric_store.py）。
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml

from agentic_studio.core.judgment import JudgmentItem
from agentic_studio.infra.data import MetricStore
from agentic_studio.infra.writing import write_section

_CITE = re.compile(r"\[([0-9A-Za-z_]+)\]")


def load_plugin(plugin_dir: str) -> dict:
    """读 plugin（skill-set）：outline.yaml + style.md。"""
    p = Path(plugin_dir)
    outline = yaml.safe_load((p / "outline.yaml").read_text(encoding="utf-8"))
    style = (p / "style.md").read_text(encoding="utf-8") if (p / "style.md").exists() else ""
    return {"outline": outline, "style": style}


def _leaves(outline: dict) -> list[dict]:
    """展平出叶子节（带 evidence 或 data_gap 的最小撰写单位）。"""
    out: list[dict] = []

    def walk(node: dict) -> None:
        kids = node.get("children")
        if kids:
            for k in kids:
                walk(k)
        else:
            out.append(node)

    for s in outline.get("sections", []):
        walk(s)
    return out


def _gather(section: dict, store: MetricStore, region: str) -> list[dict]:
    """按节的 evidence 规格调 MetricStore 取证据（series / by_region）。"""
    evs: list[dict] = []
    for spec in section.get("evidence", []) or []:
        kind, code = spec.get("kind"), spec.get("code")
        try:
            if kind == "series":
                e = store.as_evidence(code, spec.get("region", region))
            elif kind == "by_region":
                e = store.region_evidence(code, int(spec["year"]), parent=spec.get("parent", region))
            else:
                e = None
        except ValueError:
            e = None  # 白名单拒绝 → 当作无此证据
        if e:
            evs.append(e)
    return evs


def assemble(drafted: list[dict], registry: dict[str, dict]) -> tuple[str, str]:
    """[证据id]→[N] 按首次出现重编号 + 数据来源脚注。"""
    order: list[str] = []
    for d in drafted:
        for nid in _CITE.findall(d["text"]):
            if nid not in order:
                order.append(nid)
    num = {nid: i + 1 for i, nid in enumerate(order)}

    parts = []
    for d in drafted:
        text = _CITE.sub(lambda m: f"[{num[m.group(1)]}]" if m.group(1) in num else m.group(0), d["text"])
        parts.append(f"{d['heading']}\n\n{text}\n")
    body = "\n".join(parts)

    refs = ["## 数据来源", ""]
    for nid in order:
        e = registry.get(nid, {})
        refs.append(f"[{num[nid]}] {e.get('title', nid)}（{e.get('source', nid)}）")
    return body, "\n".join(refs)


def run_brief(
    plugin_dir: str,
    store: MetricStore,
    model_spec: str,
    workspace: str,
    *,
    verifier: Any = None,
    on_event: Callable[[str, Any], None] | None = None,
) -> dict:
    """跑通 grounded-write：plugin → 逐节取证据+撰写 → 装配 → 落 workspace。"""
    plug = load_plugin(plugin_dir)
    outline, style = plug["outline"], plug["style"]
    region = outline.get("region", "四川省")
    lang = outline.get("language", "中文")
    ws = Path(workspace)
    (ws / "evidence").mkdir(parents=True, exist_ok=True)

    drafted: list[dict] = []
    registry: dict[str, dict] = {}
    all_items: list[JudgmentItem] = []

    for sec in _leaves(outline):
        sid, title = sec.get("id", "?"), sec.get("title", "")
        heading = f"## {sid} {title}"
        evidence = _gather(sec, store, region)
        for e in evidence:
            registry[e["id"]] = e
        if on_event:
            on_event("section", {"id": sid, "title": title, "evidence": len(evidence)})

        # 数据缺口：无证据且声明了 data_gap → 不调 LLM，落标注 + 判断项（不杜撰）
        if not evidence:
            gap = sec.get("data_gap", "本节暂无可用数据证据")
            drafted.append({"heading": heading, "text": f"（数据缺口：{gap}。本节待补数据后撰写。）"})
            all_items.append(JudgmentItem.make("gap", sid, f"数据缺口：{gap}", "补数据源或人工撰写"))
            continue

        section_dict = {
            "id": sid, "title": title, "content": "",
            "key_question": sec.get("key_question", ""),
            "word_count": sec.get("target_words") or 0,
        }
        text, items, stats = write_section(
            section_dict, evidence, model_spec, lang=lang, style=style, verifier=verifier,
            on_event=lambda t, a, sid=sid: on_event and on_event(f"W:{t}", {"id": sid, **(a if isinstance(a, dict) else {})}),
        )
        drafted.append({"heading": heading, "text": text})
        all_items.extend(items)
        if on_event:
            on_event("section_done", {"id": sid, "wc": stats.get("word_count"), "dangling": stats.get("dangling")})

    body, refs = assemble(drafted, registry)
    title = outline.get("title", "简报")
    manuscript = f"# {title}\n\n{body}\n\n{refs}\n"
    (ws / "manuscript.md").write_text(manuscript, encoding="utf-8")
    (ws / "evidence" / "manifest.json").write_text(
        json.dumps({k: {"title": v["title"], "source": v["source"]} for k, v in registry.items()},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    queue = "# 判断队列\n\n" + "\n".join(
        f"- [{it.type} L{it.leverage}] ({it.ref}) {it.detail} → {it.suggested_action}"
        for it in sorted(all_items, key=lambda x: -x.leverage)
    )
    (ws / "judgment_queue.md").write_text(queue, encoding="utf-8")
    return {
        "manuscript_path": str(ws / "manuscript.md"),
        "sections": len(drafted),
        "evidence": len(registry),
        "judgment_items": len(all_items),
    }
