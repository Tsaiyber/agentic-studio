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
    """一次工具调用：名称、参数、结果预览、成败。

    参数与结果是轨迹里**最高价值的监督信号**（本文件 docstring）。此前只记名称与成败，
    E3 证伪与"从轨迹学 triage"都拿不到可学的东西。为兼顾体积与隐私：
    - `args` 按 key 对敏感值脱敏（dsn / password / token / key / secret），长字符串截断；
    - `result` 只留前若干字符的预览（全文本就在 workspace，需要时回读，workspace-as-state）。
    """

    name: str
    call_id: str = ""                    # 按 id 而非 name 配对（同名工具可并行/重复调用）
    args: dict | None = None             # 已脱敏 + 截断
    result: str | None = None            # 截断预览
    is_error: bool = False


class TrajectoryStep(BaseModel):
    """轨迹中的一步：user 输入 / assistant 回合（含工具调用与结果）/ 一次人的裁决。"""

    index: int
    role: str                                            # "user" | "assistant" | "judgment"
    text: str = ""
    tools: list[ToolCall] = Field(default_factory=list)
    permission: dict | None = None                       # 人审请求/决定（高价值监督信号）
    judgment: dict | None = None         # 判断队列裁决 {item_id,status,note}（人的高杠杆信号）
    error: str | None = None
    usage: dict | None = None            # 回合用量/成本 {model,input,output,cost}（E2）


class TrajectoryRecord(BaseModel):
    """一个会话的完整轨迹（由 JSONL 逐行 step 装配而成，供分析或回放）。"""

    session_id: str
    steps: list[TrajectoryStep] = Field(default_factory=list)
