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
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from agentic_studio.core.judgment import JudgmentItem
from agentic_studio.infra.data import MetricStore
from agentic_studio.infra.writing import write_section

_CITE = re.compile(r"\[([0-9A-Za-z_]+)\]")


@dataclass
class BriefScope:
    """简报范围（对话意图解析的落点）：地区（可多，支持对比）、年份区间、是否下钻分区。"""

    regions: list[str] = field(default_factory=lambda: ["四川省"])
    years: tuple[int, int] | None = None      # None = 全部年份
    breakdown: bool = True                     # 是否做省→市州下钻（by_region 节）
    sections: list[str] = field(default_factory=list)  # 顶层章节 id（如 ["1","3"]）；空=全部

    def label(self) -> str:
        yr = f"{self.years[0]}—{self.years[1]}年" if self.years else "历年"
        sec = f"，章节 {'/'.join(self.sections)}" if self.sections else ""
        return f"{'、'.join(self.regions)}（{yr}{sec}）"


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


def _clamp_year(y: int, scope: BriefScope) -> int:
    if scope.years:
        return max(scope.years[0], min(scope.years[1], y))
    return y


def _gather(section: dict, store: MetricStore, scope: BriefScope) -> list[dict]:
    """按节的 evidence 规格 + scope（地区/年份/下钻）调 MetricStore 取证据。

    - series：对 scope.regions 每个地区各取一条（多地区即天然支持对比）。
    - by_region：仅当 breakdown 开；对 scope 中的省级地区做下钻（市级有数据，区县无 → 自然为空）。
    """
    evs: list[dict] = []
    for spec in section.get("evidence", []) or []:
        kind, code = spec.get("kind"), spec.get("code")
        try:
            if kind == "series":
                for r in scope.regions:
                    e = store.as_evidence(code, spec.get("region", r), years=scope.years)
                    if e:
                        evs.append(e)
            elif kind == "by_region" and scope.breakdown:
                yr = _clamp_year(int(spec["year"]), scope)
                for r in scope.regions:
                    e = store.region_evidence(code, yr, parent=spec.get("parent", r))
                    if e:
                        evs.append(e)
        except ValueError:
            continue  # 白名单/无数据 → 当作无此证据（诚实留空，后续标缺口）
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
    scope: BriefScope | None = None,
    verifier: Any = None,
    on_event: Callable[[str, Any], None] | None = None,
) -> dict:
    """跑通 grounded-write：plugin + scope → 逐节取证据+撰写 → 装配 → 落 workspace。"""
    plug = load_plugin(plugin_dir)
    outline, style = plug["outline"], plug["style"]
    lang = outline.get("language", "中文")
    if scope is None:
        scope = BriefScope(regions=[outline.get("region", "四川省")])
    ws = Path(workspace)
    (ws / "evidence").mkdir(parents=True, exist_ok=True)

    drafted: list[dict] = []
    registry: dict[str, dict] = {}
    all_items: list[JudgmentItem] = []

    leaves = _leaves(outline)
    if scope.sections:  # 按顶层章节过滤（如只写"数量变化"+"结构变化"）
        leaves = [s for s in leaves if str(s.get("id", "")).split(".")[0] in scope.sections]
    for sec in leaves:
        sid, title = sec.get("id", "?"), sec.get("title", "")
        heading = f"## {sid} {title}"
        evidence = _gather(sec, store, scope)
        for e in evidence:
            registry[e["id"]] = e
        if on_event:
            on_event("section", {"id": sid, "title": title, "evidence": len(evidence)})

        # 数据缺口：无证据且声明了 data_gap → 不调 LLM，落标注 + 判断项（不杜撰）
        if not evidence:
            gap = sec.get("data_gap", "本节暂无可用数据证据")
            drafted.append({"heading": heading, "text": f"（数据缺口：{gap}。本节待补数据后撰写。）"})
            all_items.append(JudgmentItem.make("gap", sid, gap, "补数据源或人工撰写"))
            continue

        scope_note = (
            f"【范围限定】本节只写 {'、'.join(scope.regions)}（{scope.label()}）。"
            "严格只用下列证据中**该地区**的数字，不要写其它地区、不要写'全省'除非证据就是全省、"
            "更不得编造证据里没有的数字（如省级总量）。证据里地区名是什么就写什么。"
        )
        section_dict = {
            "id": sid, "title": title, "content": scope_note,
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
    doc_title = f"{'、'.join(scope.regions)}{outline.get('title', '简报')}"
    sub = f"_（范围：{scope.label()}）_"
    manuscript = f"# {doc_title}\n\n{sub}\n\n{body}\n\n{refs}\n"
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
        "scope": scope.label(),
        "sections": len(drafted),
        "evidence": len(registry),
        "judgment_items": len(all_items),
        "gaps": [it.detail for it in all_items if it.type == "gap"],
    }
