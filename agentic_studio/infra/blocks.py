"""Building-block 能力 —— 领域无关可复用编排原语（研究子环 / fanout / 写作微环 / number_check）。

这些是 **capability**（可复用组合单位），但角色是 **building-block**：`agent_facing=False`，
不注入为 agent 工具（守 architecture.md 不变量 9——agent 只见能力级动作，不见检索/核验微步），
而是由 **workflow 骨架**从注册表解析后组合调用（见 docs/refactor-capability-decomposition.md）。

工厂返回**编排 callable**（不是 langchain 工具）。`resolve_blocks(registry)` 把注册表里的四个
原语解析成一束 `BuildingBlocks`，注入给 workflow 骨架（`run_brief` / `generate_v0`）——骨架因此
**不写死** `from infra.writing import write_section`，而是消费注入的原语（组合点显式、可替换）。

同一批原语在不同流程里**不同组合**，这正是「独立可复用」的实证：
- grounded-write（DB 路径，`run_brief`）：writing-microloop（内含 number-check）。
- grounded-write（语料路径，`generate_v0`）：research-loop → writing-microloop。
- 深研究 / research-once-write-many：research-loop + recursive-fanout。
- 未来数据计算骨架（roadmap B1）：research-loop（了解数据）+ writing-microloop（组织输出）。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import cache
from typing import TYPE_CHECKING, Any

from agentic_studio.core.unit import UnitKind, UnitManifest

if TYPE_CHECKING:
    from agentic_studio.core.unit import UnitRegistry

# 规范名（唯一真相；chat_runtime 注册与 resolve_blocks 解析都引这里）
RESEARCH_LOOP = "research-loop"
RECURSIVE_FANOUT = "recursive-fanout"
WRITING_MICROLOOP = "writing-microloop"
NUMBER_CHECK = "number-check"

BLOCK_NAMES = (RESEARCH_LOOP, RECURSIVE_FANOUT, WRITING_MICROLOOP, NUMBER_CHECK)


@dataclass(frozen=True)
class BuildingBlocks:
    """一次解析出的编排原语束，注入给 workflow 骨架消费（替代直接 import）。"""

    research_scope: Callable[..., Any]   # run_research_scope（研究子环）
    research_fanout: Callable[..., Any]  # research_fanout（递归 fanout）
    write_section: Callable[..., Any]    # write_section（写作微环，内含 number_check）
    number_check: Callable[..., Any]     # number_check（数字护栏：未着地数字子集）
    mark_numbers: Callable[..., Any]     # mark_numbers（PCN 表现层：逐数 verified 标记）


# ───────────────────────── 工厂：返回编排 callable（非 agent 工具）─────────────────────────


def make_research_loop() -> Callable[..., Any]:
    """研究子环原语：状态外置 policy 循环，语料内检索→核验→curate 产证据（领域无关）。"""
    from agentic_studio.infra.research.loop import run_research_scope

    return run_research_scope


def make_recursive_fanout() -> Callable[..., Any]:
    """递归 fanout 原语：语料感知 planning + 广度均分 + 确定性 merge + bridge 提档 → 共享证据池。"""
    from agentic_studio.infra.research.fanout import research_fanout

    return research_fanout


def make_writing_microloop() -> Callable[..., Any]:
    """写作微环原语：compose→measure→expand→cite_check + number_check 确定性自纠环（领域无关）。"""
    from agentic_studio.infra.writing.compose import write_section

    return write_section


def make_number_check() -> dict[str, Callable[..., Any]]:
    """数字护栏原语：mark_numbers（逐数对源 verified）+ number_check（未通过子集）。零 LLM 成本。"""
    from agentic_studio.infra.writing.compose import mark_numbers, number_check

    return {"number_check": number_check, "mark_numbers": mark_numbers}


# ───────────────────────── 注册 + 解析 ─────────────────────────


def register_building_blocks(reg: UnitRegistry) -> None:
    """把四个原语登记为 kind=capability、agent_facing=False 的一等单位（供 workflow 组合）。"""
    reg.register(
        UnitManifest(
            name=RESEARCH_LOOP, kind=UnitKind.CAPABILITY, agent_facing=False,
            description="研究子环：外置状态 policy 循环，检索→核验→curate 产证据（可复用原语）",
        ),
        factory=make_research_loop, origin="builtin",
    )
    reg.register(
        UnitManifest(
            name=RECURSIVE_FANOUT, kind=UnitKind.CAPABILITY, agent_facing=False,
            description="递归 fanout：语料感知 planning + 广度均分 + 确定性 merge → 证据池",
        ),
        factory=make_recursive_fanout, origin="builtin",
    )
    reg.register(
        UnitManifest(
            name=WRITING_MICROLOOP, kind=UnitKind.CAPABILITY, agent_facing=False,
            description="写作微环：compose→expand→cite_check + 确定性自纠环（含 number-check）",
        ),
        factory=make_writing_microloop, origin="builtin",
    )
    reg.register(
        UnitManifest(
            name=NUMBER_CHECK, kind=UnitKind.CAPABILITY, agent_facing=False,
            description="数字护栏（PCN）：载荷数字逐个对源机检，未通过入判断队列（零 LLM）",
        ),
        factory=make_number_check, origin="builtin",
    )


def resolve_blocks(registry: UnitRegistry) -> BuildingBlocks:
    """从注册表解析四个原语成一束（工厂即 import，故这是「组合点」的落地）。"""
    nc = registry.get(NUMBER_CHECK).factory()  # type: ignore[misc]
    return BuildingBlocks(
        research_scope=registry.get(RESEARCH_LOOP).factory(),      # type: ignore[misc]
        research_fanout=registry.get(RECURSIVE_FANOUT).factory(),  # type: ignore[misc]
        write_section=registry.get(WRITING_MICROLOOP).factory(),   # type: ignore[misc]
        number_check=nc["number_check"],
        mark_numbers=nc["mark_numbers"],
    )


@cache
def default_blocks() -> BuildingBlocks:
    """默认原语束（从内置注册表解析）。供 workflow 骨架在未显式注入 blocks 时回退——

    仍是「从注册表解析」而非裸 import，保持单一真相（组合源=注册表）。惰性 import 避环。
    """
    from agentic_studio.workflows.chat_runtime import DEFAULT_UNIT_REGISTRY

    return resolve_blocks(DEFAULT_UNIT_REGISTRY)
