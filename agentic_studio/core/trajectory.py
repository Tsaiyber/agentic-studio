"""决策轨迹的数据契约（roadmap E1）。

结构化记录会话的决策轨迹（observation → action → outcome → 人裁决），服务后续学习
（RL / SFT / 从轨迹学 triage）与核心假设的证伪实验（architecture.md §6）。纯 Pydantic，
零 infra 依赖；落盘与事件聚合由 infra/trajectory.py 的 recorder 负责。

轨迹中最高价值的是监督信号——工具调用、错误、人审决定、判断队列裁决——它们由检索 / 证据 /
验证 / 判断队列产出，是稀缺且高质量的标签。
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class ToolCall(BaseModel):
    """一次工具调用的记录（名称与成败；参数/结果暂不全量记录，控制体积与隐私）。"""

    name: str
    is_error: bool = False


class TrajectoryStep(BaseModel):
    """轨迹中的一步：一条 user 输入，或一个 assistant 回合（含其工具调用与结果）。"""

    index: int
    role: str                                            # "user" | "assistant"
    text: str = ""
    tools: list[ToolCall] = Field(default_factory=list)
    permission: dict | None = None                       # 人审请求/决定（高价值监督信号）
    error: str | None = None
    usage: dict | None = None            # 回合用量/成本 {model,input,output,cost}（E2）


class TrajectoryRecord(BaseModel):
    """一个会话的完整轨迹（由 JSONL 逐行 step 装配而成，供分析或回放）。"""

    session_id: str
    steps: list[TrajectoryStep] = Field(default_factory=list)
