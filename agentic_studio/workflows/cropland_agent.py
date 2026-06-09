"""对话 agent —— 把「意图 → 拉起 skill → 按 scope 执行 grounded-brief」接起来。

**领域无关**：全部 policy（怎么理解请求、意图→scope、诚实处理缺口、约束）来自 plugin 的
**SKILL.md**——本文件**不硬编码任何领域知识**，换 plugin（不同 SKILL.md）即换领域。

两种对话外壳，共用同一组工具（`_make_brief_tools`）：
- `build_brief_agent`：**裸 langgraph** `create_react_agent`（轻、无 VFS；快速验证意图→执行）。
- `build_brief_session`：**DeepAgentsSession（Mirage 统一 workspace）**——产出落 VFS（/manuscript.md、
  /evidence/），agent 经 VFS 文件工具读产物再汇报（read-from-artifact，workspace-as-state）；
  skill 与参考文档挂进同一 workspace（/skills、/corpus）。这是「统一 workspace」的落点。

工具内部调 `grounded_brief.run_brief`（DB 证据经 MetricStore 安全中介取数，agent 不写 SQL）。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from langchain_core.tools import tool

from agentic_studio.infra.data import MetricStore
from agentic_studio.infra.llm import get_chat_model
from agentic_studio.infra.research.verify import Verifier
from agentic_studio.workflows.grounded_brief import BriefScope, run_brief


def _make_brief_tools(plugin_dir: str, store: MetricStore, model_spec: str, workspace: str) -> list:
    """两种外壳共用的工具：data_availability + generate_brief（带 in-loop 保真）。"""
    verifier = Verifier(model_spec)

    @tool
    def data_availability() -> str:
        """查询耕地指标数据库**实际有哪些地区/层级/年份**的数据。
        当不确定用户要的地区或粒度（尤其区县）是否有数据时调用。"""
        av = store.available_regions()
        cities = av.get("city", [])
        yrs = store.years()
        return (
            f"有数据的层级与地区：\n"
            f"- 省级：{'、'.join(av.get('province', []))}\n"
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
        生成的简报正文会写入工作区 /manuscript.md（可 read 查看）。返回摘要+正文。"""
        bad = [r for r in regions if not store.has_data(r)]
        if bad:
            return (f"以下地区在库中无数据，无法生成：{'、'.join(bad)}。"
                    f"数据仅到市（州）级；可调 data_availability 查看可用地区。")
        years = (year_from, year_to) if year_from and year_to else None
        scope = BriefScope(regions=regions, years=years, breakdown=breakdown, sections=sections or [])
        res = run_brief(plugin_dir, store, model_spec, workspace, scope=scope, verifier=verifier)
        gaps = "；".join(res["gaps"]) if res["gaps"] else "无"
        body = Path(res["manuscript_path"]).read_text(encoding="utf-8")
        return (
            f"已生成简报。范围：{res['scope']}；{res['sections']} 节，DB 证据 {res['evidence']} 条，"
            f"判断队列 {res['judgment_items']} 项；数据缺口：{gaps}\n"
            f"正文已写入工作区 /manuscript.md。\n\n"
            "【以下是简报正文。向用户汇报时只能引用此正文中的内容与数字，"
            "严禁改写、四舍五入或编造任何数字；如需概述也必须忠于下文】\n"
            f"{body}"
        )

    return [data_availability, generate_brief]


def build_brief_agent(
    plugin_dir: str, store: MetricStore, model_spec: str, workspace: str, *, checkpointer: Any = None
) -> Any:
    """裸 langgraph 外壳（无 VFS）：SKILL.md(policy) + 工具。"""
    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.prebuilt import create_react_agent

    skill = (Path(plugin_dir) / "SKILL.md").read_text(encoding="utf-8")
    return create_react_agent(
        get_chat_model(model_spec, temperature=0),
        _make_brief_tools(plugin_dir, store, model_spec, workspace),
        prompt=skill,
        checkpointer=checkpointer or MemorySaver(),
    )


def build_brief_session(
    plugin_dir: str,
    store: MetricStore,
    model_spec: str,
    workspace_root: str,
    *,
    corpus_dir: str | None = None,
    session_id: str = "brief",
) -> Any:
    """统一 workspace 外壳（DeepAgentsSession + Mirage VFS）。

    - workspace_root 挂为 VFS "/"：生成的 /manuscript.md、/evidence/ 即 workspace 状态面，
      agent 用文件工具（ls/read）读产物再汇报（read-from-artifact）。
    - skill 源目录挂 /skills；参考文档/语料目录（corpus_dir）挂只读 /corpus（"参考文档、md/txt 入 workspace"）。
    - DB 仍经 MetricStore 安全取数（不挂 run_sql）。
    返回 SessionEngine（.prompt(msg) 流式事件 / .close()）。
    """
    from agentic_studio.infra.deepagents_engine import DeepAgentsSession

    skill = (Path(plugin_dir) / "SKILL.md").read_text(encoding="utf-8")
    mounts = {"/skills": str(Path(plugin_dir).parent)}
    if corpus_dir:
        mounts["/corpus"] = corpus_dir
    return DeepAgentsSession(
        session_id=session_id,
        workspace_root=workspace_root,
        model=model_spec,
        tools=_make_brief_tools(plugin_dir, store, model_spec, workspace_root),
        system_prompt=skill,
        skills_mounts=mounts,
    )
