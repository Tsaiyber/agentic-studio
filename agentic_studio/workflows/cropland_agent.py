"""对话 agent —— 把「意图 → 拉起 skill → 按 scope 执行 grounded-brief」接起来（langgraph）。

形态（docs/engineering.md §1-7 的对话外壳，langgraph 版）：
- **policy = SKILL.md**：plugin 的 SKILL.md 作为系统提示挂载，教 agent 怎么理解简报请求、
  把自然语言解析成 scope、诚实处理数据缺口。
- **工具**：`data_availability()`（有哪些地区/层级/年份的数据，供诚实提示）+
  `generate_brief(...)`（按 scope 拉起 grounded-write 引擎执行）。
- **引擎**：工具内部调 `grounded_brief.run_brief`（research-free，DB 证据），数据经 MetricStore
  安全中介层（agent 不写 SQL）。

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
from agentic_studio.workflows.grounded_brief import BriefScope, run_brief

_AGENT_GUIDE = """

# 你的职责（对话 → 执行）
你是耕地时空演变简报助手。用户在对话中提出简报需求时：
1. **解析意图 → scope**：从用户话里抽出 **地区（可多个，支持对比）/ 年份区间 / 是否按市州下钻 / 关心哪些章节**。
   章节编号：1 数量变化、2 人均、3 结构流向、4 空间格局、5 生态格局、6 原因分析。
   用户没说的用合理默认（地区缺省=四川省；年份缺省=全部；章节缺省=全部）。
2. **数据存在性优先**：若不确定某地区/层级有没有数据，先调 `data_availability`。
   **数据只到「市（州）」级，没有区县数据**；用户要区县时**如实告知"区县无数据，仅能到市级"**，
   不要假装能做、不要编造数字。
3. **执行**：调 `generate_brief` 按解析出的 scope 生成简报。
4. **如实汇报**：回报生成范围、产出路径、以及**数据缺口/判断队列**（如人均缺人口数据）。诚实第一。
不要自己编造任何数字——所有数字来自工具产出（DB 证据）。

# 约束
- 一次请求只对**真正需要生成的范围**调一次 `generate_brief`；**不要重复生成已生成过的简报**。
- 用户问到无数据的地区（如区县）时，**只如实告知 + 给可行替代**（如改用其所属市），**不要**再去重跑别的简报。
"""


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
        res = run_brief(plugin_dir, store, model_spec, workspace, scope=scope)
        gaps = "；".join(res["gaps"]) if res["gaps"] else "无"
        return (
            f"已生成简报。范围：{res['scope']}；章节 {res['sections']} 节，"
            f"DB 证据 {res['evidence']} 条，判断队列 {res['judgment_items']} 项。\n"
            f"数据缺口：{gaps}\n产出：{res['manuscript_path']}"
        )

    model = get_chat_model(model_spec, temperature=0)
    return create_react_agent(
        model,
        [data_availability, generate_brief],
        prompt=skill + _AGENT_GUIDE,
        checkpointer=checkpointer or MemorySaver(),
    )
