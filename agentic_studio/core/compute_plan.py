"""计算图的数据契约（数据计算骨架 B1「复杂档」）——多分支 / 循环 / 检查点。

纯 Pydantic（core 层，零 infra 依赖，可序列化、可被 agent 结构化输出直接产出）。执行见
`infra/compute_graph.py`。

**为什么是声明式 plan 而不是让 agent 写一个大脚本**：架构纪律 7「硬约束以确定性控制实现，
不依赖提示词」。agent 产出 plan（结构化输出），由确定性 runner 执行——于是分支/循环/重试的
语义可复现、可检查点、可复核，而不是埋在一段自由代码里。

**谓词必须确定性**（读某步 outputs 里的 JSON 字段与阈值比较），**不能是 LLM 判断**：
否则「同输入 + 同代码 + 同环境 → 同结果」不成立，计算 grounding（B2）随之失效。
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, model_validator

_OPS = ("equals", "ne", "lt", "lte", "gt", "gte")


class Predicate(BaseModel):
    """确定性谓词：读 `<step>/outputs/<file>` 这个 JSON 的 `key`，与给定值比较。

    用于 `when`（分支是否走）与 `repeat.until`（循环是否停）。恰好给一个比较算子。
    """

    step: str                      # 读哪一步的输出
    file: str                      # 该步 outputs/ 下的 JSON 文件名
    key: str                       # JSON 顶层字段名
    equals: Any = None
    ne: Any = None
    lt: float | None = None
    lte: float | None = None
    gt: float | None = None
    gte: float | None = None

    @model_validator(mode="after")
    def _exactly_one_op(self) -> Predicate:
        given = [op for op in _OPS if getattr(self, op) is not None]
        if len(given) != 1:
            raise ValueError(f"谓词须且仅须一个比较算子（{'/'.join(_OPS)}），实得 {given}")
        return self

    def check(self, payload: dict) -> bool:
        """对已载入的 JSON 判定。字段缺失 → False（fail-closed：判不了就当不成立）。"""
        if self.key not in payload:
            return False
        v = payload[self.key]
        if self.equals is not None:
            return bool(v == self.equals)
        if self.ne is not None:
            return bool(v != self.ne)
        try:
            fv = float(v)
        except (TypeError, ValueError):
            return False
        if self.lt is not None:
            return fv < self.lt
        if self.lte is not None:
            return fv <= self.lte
        if self.gt is not None:
            return fv > self.gt
        return fv >= self.gte  # type: ignore[operator]


class Repeat(BaseModel):
    """循环：本步反复跑，直到 `until` 成立或达到 `max_iters`（硬上限，防跑飞）。"""

    until: Predicate
    max_iters: int = Field(default=5, ge=1, le=100)


class ComputeStep(BaseModel):
    """一个计算步：在受控沙箱里跑一段纯计算代码。

    - `needs`：上游步骤（DAG 边）。上游 outputs 会被投放到本步的 `inputs/<need_id>/`。
    - `when`：分支闸——谓词不成立则本步 `skipped`（其下游随之 skipped）。
    - `repeat`：循环——每轮一个独立作业（指纹不同，不会被增量跳过误判）。
    """

    id: str
    code: str
    needs: list[str] = Field(default_factory=list)
    when: Predicate | None = None
    repeat: Repeat | None = None
    timeout: float | None = None


class ComputePlan(BaseModel):
    """一张计算图。`validate_dag()` 在**提交期**拒绝坏图（早失败，别等跑到一半）。"""

    name: str = "compute"
    steps: list[ComputeStep]

    def by_id(self) -> dict[str, ComputeStep]:
        return {s.id: s for s in self.steps}

    def validate_dag(self) -> None:
        ids = [s.id for s in self.steps]
        if len(ids) != len(set(ids)):
            dup = sorted({i for i in ids if ids.count(i) > 1})
            raise ValueError(f"步骤 id 重复：{dup}")
        known = set(ids)
        for s in self.steps:
            for n in s.needs:
                if n not in known:
                    raise ValueError(f"步骤 '{s.id}' 依赖不存在的步骤 '{n}'")
            for p in (s.when, s.repeat.until if s.repeat else None):
                if p is not None and p.step not in known:
                    raise ValueError(f"步骤 '{s.id}' 的谓词引用了不存在的步骤 '{p.step}'")
        self._reject_cycles()

    def _reject_cycles(self) -> None:
        graph = {s.id: list(s.needs) for s in self.steps}
        state: dict[str, int] = {}  # 0=未访 1=在栈 2=已完

        def visit(node: str, path: list[str]) -> None:
            if state.get(node) == 2:
                return
            if state.get(node) == 1:
                cyc = " → ".join([*path[path.index(node):], node])
                raise ValueError(f"计算图存在环：{cyc}")
            state[node] = 1
            for dep in graph[node]:
                visit(dep, [*path, node])
            state[node] = 2

        for n in graph:
            visit(n, [])
