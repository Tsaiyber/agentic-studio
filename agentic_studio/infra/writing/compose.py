"""写作子环 · 自主写作微环（架构 §6/§8 微观自纠）。

compose（按证据写一节）→ measure→expand（字数软目标，差不多即可）→ cite-check（[id] 解析）
→ 产出判断队列条目（悬空引用 / 字数缺口）。verify/矛盾检测的载荷论断由研究侧或收尾保真补。

`count_words`/`cite_check` 是确定性自检（agent 微观闭环的"传感器"，§8）。
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from agentic_studio.core.judgment import JudgmentItem
from agentic_studio.infra.llm import get_chat_model

_CJK = re.compile(r"[一-鿿]")
_WORD = re.compile(r"[A-Za-z]+")
_CITE = re.compile(r"\[([0-9A-Za-z_]+)\]")
_SENT = re.compile(r"[^。！？\n]+")
_DIGIT = re.compile(r"\d")
MAX_VERIFY = 5  # 每节最多核对的载荷论断数（控成本）

MAX_EXPAND = 3
TOL = 0.15  # 字数容差："差不多就行"


def count_words(text: str) -> int:
    """CJK 字 + 英文词（中文专著的字数口径，仿手稿测量）。"""
    return len(_CJK.findall(text or "")) + len(_WORD.findall(text or ""))


def cite_check(text: str, valid_ids: list[str]) -> dict:
    """检查正文里的 [id] 引用是否都在证据集中。"""
    cited = set(_CITE.findall(text or ""))
    valid = set(valid_ids)
    return {
        "cited": sorted(cited),
        "dangling": sorted(cited - valid),       # 引用了不在证据中的 id（危险）
        "uncited_evidence": sorted(valid - cited),  # 给了但没用上的证据
    }


_COMPOSE_SYS = (
    "你是严谨的学术写作 agent。依据【章节规格】和【证据】撰写这一节正文（语言：{lang}）。\n"
    "硬规则：① 每个事实论断后用 [node_id] 标注其证据来源；② 只用所给证据，严禁编造、"
    "严禁引用证据集之外的 id；③ 围绕 key_question 展开、覆盖内容要求；④ 目标约 {target} 字。\n"
    "**论断强度须匹配证据强度**：证据带重要性标签——`very_high/high` = 直接证据，可径直断言；"
    "`fair/low` = 佐证/旁证/类比，**必须**用「可类比 / 间接表明 / 作为佐证 / 有待进一步证实」"
    "等措辞，**不得**当作直接试验结论自信断言。\n"
    "直接输出正文，不要前言/解释/标题。"
)
_EXPAND_SYS = (
    "下面这节正文约 {wc} 字，目标 {target} 字，偏少。在**不偏题、不编造、不引证据外 id** 的前提下，"
    "基于【证据】扩展薄弱处（深化机理、补充对比、展开论证），继续用 [node_id] 标注。"
    "输出**完整的扩展后正文**（不是补丁），语言：{lang}。"
)


def _load_bearing(text: str, valid_ids: list[str]) -> list[tuple[str, list[str]]]:
    """抽"带引用 + 含数字"的载荷论断（客观可查子集）→ [(句, 引用的id)]。"""
    out: list[tuple[str, list[str]]] = []
    valid = set(valid_ids)
    for sent in _SENT.findall(text):
        cids = [i for i in _CITE.findall(sent) if i in valid]
        if cids and _DIGIT.search(sent):
            out.append((sent.strip(), cids))
    return out


def _ev_block(evidence: list[dict]) -> str:
    return "\n".join(
        f"[{e['id']}]<{e.get('importance', 'fair')}> {e.get('title', '')}: {e.get('text', '')}"
        for e in evidence
    )


def compose_section(model: Any, section: dict, ev_block: str, lang: str, target: int, style: str = "") -> str:
    sys = _COMPOSE_SYS.format(lang=lang, target=target or 800)
    if style:
        sys += f"\n\n【文风指南（须遵循）】\n{style}"
    user = (
        f"【章节规格】\n标题：{section.get('title', '')}\n"
        f"内容要求：{section.get('content', '')}\n"
        f"key_question：{section.get('key_question', '')}\n\n"
        f"【证据】(只能引用这些 id)\n{ev_block}"
    )
    return getattr(model.invoke([("system", sys), ("human", user)]), "content", "").strip()


def expand_section(model: Any, ev_block: str, text: str, wc: int, target: int, lang: str, style: str = "") -> str:
    sys = _EXPAND_SYS.format(wc=wc, target=target, lang=lang)
    if style:
        sys += f"\n\n【文风指南（须遵循）】\n{style}"
    user = f"【证据】\n{ev_block}\n\n【当前正文】\n{text}"
    return getattr(model.invoke([("system", sys), ("human", user)]), "content", "").strip()


def write_section(
    section: dict,
    evidence: list[dict],
    model_spec: str,
    *,
    lang: str = "中文",
    style: str = "",  # 文风指南（plugin 供，policy 外置）；附加进 compose/expand 系统提示
    max_expand: int = MAX_EXPAND,
    verifier: Any = None,  # 有 .verify(claim, source)→(verdict,reason) 则 in-loop 保真（§8）
    on_event: Callable[[str, Any], None] | None = None,
) -> tuple[str, list[JudgmentItem], dict]:
    """写一节：compose → measure→expand（到≈目标）→ cite-check → 产判断条目。

    返回 (正文, 判断队列条目, 统计)。
    """
    model = get_chat_model(model_spec, temperature=0.4)
    valid_ids = [e["id"] for e in evidence]
    ev = _ev_block(evidence)
    sid = section.get("id", "?")
    target = section.get("word_count") or 0

    text = compose_section(model, section, ev, lang, target, style)
    if on_event:
        on_event("compose", {"section": sid, "wc": count_words(text)})

    for _ in range(max_expand):
        if not target:
            break
        wc = count_words(text)
        if wc >= target * (1 - TOL):
            break
        if on_event:
            on_event("expand", {"section": sid, "wc": wc, "target": target})
        text = expand_section(model, ev, text, wc, target, lang, style)

    # ── 确定性自检 → 判断队列条目 ──
    items: list[JudgmentItem] = []
    cc = cite_check(text, valid_ids)
    for d in cc["dangling"]:
        items.append(JudgmentItem.make(
            "dangling_cite", sid, f"引用了证据集外的 [{d}]", "核对来源或删除该引用",
        ))
    # 强度错配：本节无直接证据、全为佐证（佐证合法，但须让人知道是佐证口径）
    direct = [e for e in evidence if e.get("importance") in ("very_high", "high")]
    if evidence and not direct:
        items.append(JudgmentItem.make(
            "unverified", sid,
            "本节无直接证据、全为佐证/类比（措辞已按佐证口径）",
            "按需补 research 取直接证据，或确认维持佐证口径",
        ))
    wc = count_words(text)
    if target and wc < target * (1 - TOL):
        items.append(JudgmentItem.make(
            "gap", sid, f"字数不足 {wc}/{target}（已扩 {max_expand} 轮）", "补研究或人工补写",
        ))

    # 保真 in-loop：核对"带引用 + 含数字"的载荷论断是否真被所引证据支持（§8）
    verified = 0
    if verifier is not None:
        ev_text = {e["id"]: e.get("text", "") for e in evidence}
        for sent, cids in _load_bearing(text, valid_ids)[:MAX_VERIFY]:
            src = "\n".join(ev_text.get(c, "") for c in cids)
            claim = _CITE.sub("", sent).strip()
            verdict, _r = verifier.verify(claim, src)
            verified += 1
            if verdict != "supported":
                items.append(JudgmentItem.make(
                    "contradiction" if verdict == "contradicted" else "unverified",
                    sid,
                    f"载荷论断未被所引[{','.join(cids)}]支持（{verdict}）：{claim[:36]}…",
                    "核对来源数字/事实或修正措辞",
                ))
            if on_event:
                on_event("verify", {"section": sid, "verdict": verdict, "claim": claim[:28]})
    stats = {"word_count": wc, "target": target, "verified": verified, **cc}
    if on_event:
        on_event("done", {"section": sid, "wc": wc, "dangling": cc["dangling"], "items": len(items)})
    return text, items, stats
