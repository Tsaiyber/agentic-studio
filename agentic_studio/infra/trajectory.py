"""轨迹记录器（roadmap E1）：消费 SessionEvent 流，聚合成 step，落 JSONL。

每行一个 TrajectoryStep（append-only，便于流式追加与离线分析）。纯逻辑加文件 IO，不依赖
deepagents——可喂假 SessionEvent 单测。判断队列裁决（grounded-write 特有）作为后续增强，
可在 resolve_judgment 时补记，当前版本捕获通用信号：user/assistant 文本、工具调用、错误、人审。
"""

from __future__ import annotations

import json
import threading
from pathlib import Path

from agentic_studio.core.trajectory import ToolCall, TrajectoryStep
from agentic_studio.infra.session import SessionEvent


class TrajectoryRecorder:
    """把一个会话的事件流落成 trajectory.jsonl（线程安全 append）。"""

    def __init__(self, path: str) -> None:
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._index = 0
        self._cur: TrajectoryStep | None = None
        self._tools: dict[str, ToolCall] = {}

    def record_user(self, text: str) -> None:
        """记录一条 user 输入（即时落盘）。"""
        self._write(TrajectoryStep(index=self._next(), role="user", text=text))

    def consume(self, ev: SessionEvent) -> None:
        """消费一个引擎事件，聚合进当前 assistant step。"""
        t = ev.type
        if t == "turn_start":
            self._cur = TrajectoryStep(index=self._next(), role="assistant")
            self._tools = {}
        elif t == "text_delta" and self._cur is not None:
            self._cur.text += ev.text
        elif t == "tool_start" and self._cur is not None:
            tc = ToolCall(name=ev.tool_name)
            self._cur.tools.append(tc)
            self._tools[ev.tool_name] = tc
        elif t == "tool_end":
            tc = self._tools.get(ev.tool_name)
            if tc is not None:
                tc.is_error = ev.is_error
        elif t == "permission_request" and self._cur is not None:
            self._cur.permission = dict(ev.data)
        elif t == "usage" and self._cur is not None:
            self._cur.usage = dict(ev.data)  # 回合用量/成本（观测/成本闭环，E2）
        elif t == "error":
            if self._cur is None:
                self._cur = TrajectoryStep(index=self._next(), role="assistant")
            self._cur.error = ev.text
        elif t == "agent_end":
            self.end_turn()

    def end_turn(self) -> None:
        """把当前 assistant step 落盘并清空（agent_end 或 error 后调用）。"""
        if self._cur is not None:
            self._write(self._cur)
            self._cur = None

    def _next(self) -> int:
        i = self._index
        self._index += 1
        return i

    def _write(self, step: TrajectoryStep) -> None:
        line = json.dumps(step.model_dump(), ensure_ascii=False)
        with self._lock:
            with self._path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
