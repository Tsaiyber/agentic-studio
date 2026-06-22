"""TaskSpec / ResearchScope —— workflow 的统一入口规范（架构 §6.4）。

由 CLI/API 在任务启动时构造，写入 workspace/.task.json。
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ResearchScope(BaseModel):
    """本次任务可用的数据源范围。"""

    vfs_includes: list[str] = Field(default_factory=list, description="纳入索引的 VFS 路径")
    use_web_search: bool = True
    mcp_servers: list[str] = Field(default_factory=list)


class ResearchBrief(BaseModel):
    """deepresearch 的输入 schema（架构 §5.5）：指令注入，可从文档或对话灌入。

    （原在 core/workflow.py；该文件除此外仅余已废弃的输入 schema，已退役并入此处。）
    """

    topic: str
    content_requirements: str = Field(default="", description="要覆盖什么（可详细注入）")
    structure: str | None = Field(default=None, description="outline / 章节约束；None = 自由")
    style_guide: str | None = Field(default=None, description="语气/术语，或指向一篇参考文档")
    source_scope: ResearchScope = Field(default_factory=ResearchScope)
    output_constraints: dict = Field(default_factory=dict, description="长度/格式")


class TaskSpec(BaseModel):
    """统一任务规范。

    - workflow_id: 选统一注册表（core.unit.UnitRegistry）里的功能单位（kind=workflow）。
    - inputs: 由该 workflow 的输入 schema（如 ResearchBrief）校验。
    """

    task_id: str
    workflow_id: str = "chat"
    workspace_path: str
    inputs: dict[str, Any] = Field(default_factory=dict)

    research_scope: ResearchScope = Field(default_factory=ResearchScope)
    config: dict[str, Any] = Field(default_factory=dict)
