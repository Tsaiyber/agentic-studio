"""对话 agent —— 把「意图 → 拉起 skill → 按 scope 执行 grounded-brief」接起来（langgraph）。

**领域无关**：全部 policy（怎么理解请求、意图→scope、诚实处理缺口、约束）来自 plugin 的
**SKILL.md**（其「对话执行：意图→scope」节）——本文件**不硬编码任何领域知识**，换 plugin
（不同 SKILL.md）即换领域。这是「能力(代码) vs plugin(policy/skill)」分离的落点。

- **policy = SKILL.md**：作为系统提示整体挂载。
- **工具**：`data_availability()`（有哪些地区/层级/年份数据）+ `generate_brief(scope)`（按 scope 拉起引擎）。
- **引擎**：工具内部调 `grounded_brief.run_brief`（DB 证据，经 MetricStore 安全中介，agent 不写 SQL）。

会话记忆用 langgraph MemorySaver（thread 持久；跨进程持久留待 SqliteSaver，M4）。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from langchain_core.tools import tool
from langgraph.checkpoint.memory import MemorySaver
from langgraph.prebuilt import create_react_agent

from agentic_studio.infra.data import MetricStore
from agentic_studio.infra.llm import get_chat_model
from agentic_studio.infra.research.verify import Verifier
from agentic_studio.workflows.grounded_brief import BriefScope, run_brief


def build_brief_agent(
    plugin_dir: str,
    store: MetricStore,
    model_spec: str,
    workspace: str,
    *,
    checkpointer: Any = None,
) -> Any:
    """装配对话 agent：SKILL.md(policy) + data_availability/generate_brief 工具。"""
    skill = (Path(plugin_dir) / "SKILL.md").read_text(encoding="utf-8")
    verifier = Verifier(model_spec)  # in-loop 保真：核对正文数字真被 DB 证据支持（防编造）

    @tool
    def data_availability() -> str:
        """查询耕地指标数据库**实际有哪些地区/层级/年份**的数据。
        当不确定用户要的地区或粒度（尤其区县）是否有数据时调用。"""
        av = store.available_regions()
        prov = "、".join(av.get("province", []))
        cities = av.get("city", [])
        yrs = store.years()
        return (
            f"有数据的层级与地区：\n"
            f"- 省级：{prov}\n"
            f"- 市（州）级：{len(cities)} 个 —— {('、'.join(cities))}\n"
            f"- 区县级：**无数据**（库内指标仅到市州级）\n"
            f"有数据的年份：{min(yrs)}—{max(yrs)}（{'、'.join(map(str, yrs))}）"
        )

    @tool
    def generate_brief(
        regions: list[str],
        year_from: int = 0,
        year_to: int = 0,
        breakdown: bool = True,
        sections: list[str] | None = None,
    ) -> str:
        """按指定 scope 生成耕地时空演变简报（拉起 grounded-write 引擎）。
        regions: 一个或多个地区（省/市州；可对比，如 ['成都市','绵阳市']）。
        year_from/year_to: 年份区间（0 表示不限）。
        breakdown: 是否做省→市州下钻分析。
        sections: 顶层章节编号列表（如 ['1','3']；省略=全部）。
        返回生成摘要，含产出路径与数据缺口。"""
        bad = [r for r in regions if not store.has_data(r)]
        if bad:
            return (f"以下地区在库中无数据，无法生成：{ '、'.join(bad) }。"
                    f"数据仅到市（州）级；可调 data_availability 查看可用地区。")
        years = (year_from, year_to) if year_from and year_to else None
        scope = BriefScope(regions=regions, years=years, breakdown=breakdown, sections=sections or [])
        res = run_brief(plugin_dir, store, model_spec, workspace, scope=scope, verifier=verifier)
        gaps = "；".join(res["gaps"]) if res["gaps"] else "无"
        body = Path(res["manuscript_path"]).read_text(encoding="utf-8")
        return (
            f"已生成简报。范围：{res['scope']}；{res['sections']} 节，DB 证据 {res['evidence']} 条，"
            f"判断队列 {res['judgment_items']} 项；数据缺口：{gaps}\n"
            f"产出：{res['manuscript_path']}\n\n"
            "【以下是简报正文。向用户汇报时只能引用此正文中的内容与数字，"
            "严禁改写、四舍五入或编造任何数字；如需概述也必须忠于下文】\n"
            f"{body}"
        )

    model = get_chat_model(model_spec, temperature=0)
    return create_react_agent(
        model,
        [data_availability, generate_brief],
        prompt=skill,  # 全部 policy 来自 plugin 的 SKILL.md（含「对话执行：意图→scope」节）
        checkpointer=checkpointer or MemorySaver(),
    )
