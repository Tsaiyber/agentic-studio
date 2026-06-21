"""Workflow 输入 schema —— grounded-write / deepresearch 的指令注入契约。

> **注册表已统一到 `core.unit.UnitRegistry`（harness.md §7）。** 本文件只保留**输入 schema**
> （ResearchBrief / GroundedWriteRequest），供 CLI 与驱动器构造指令。历史的
> `WorkflowManifest / RuntimeWorkflowSpec / WorkflowRegistry / ControlMode` 已被
> `UnitManifest / UnitRegistry / ExecutionMode` 取代（见 `core/unit.py`，迁移 §29/§30）。
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from agentic_studio.core.task import ResearchScope


class ResearchBrief(BaseModel):
    """deepresearch 的 input_schema（架构 §5.5）：指令注入，可从文档或对话灌入。"""

    topic: str
    content_requirements: str = Field(default="", description="要覆盖什么（可详细注入）")
    structure: str | None = Field(default=None, description="outline / 章节约束；None = 自由")
    style_guide: str | None = Field(default=None, description="语气/术语，或指向一篇参考文档")
    source_scope: ResearchScope = Field(default_factory=ResearchScope)
    output_constraints: dict = Field(default_factory=dict, description="长度/格式")


class GroundedWriteRequest(BaseModel):
    """grounded-write 的 input_schema：领域 plugin + scope dict。

    scope 的**维度由 plugin 声明**（outline.yaml 的 scope schema），故这里是开放 dict；
    校验发生在能力层（grounded_brief.validate_scope），不在契约层预设年份/地区等领域概念。
    """

    plugin: str = Field(description="领域 plugin 名（skills 目录下的 skill-set）")
    scope: dict = Field(
        default_factory=dict, description="范围参数（键见 plugin 的 scope schema）+ 保留键 sections"
    )
