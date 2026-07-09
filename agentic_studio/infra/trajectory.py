"""轨迹记录器（roadmap E1）：消费 SessionEvent 流，聚合成 step，落 JSONL。

每行一个 TrajectoryStep（append-only，便于流式追加与离线分析）。纯逻辑加文件 IO，不依赖
deepagents——可喂假 SessionEvent 单测。

记录的是**监督信号**：user/assistant 文本、工具调用（名 + 参数 + 结果预览 + 成败）、错误、
人审决定、判断队列裁决。参数与结果是其中最高价值的部分（E3 证伪与"从轨迹学 triage"的输入），
故按 key 脱敏 + 截断后记录，而非整个不记。
"""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Any

from agentic_studio.core.trajectory import ToolCall, TrajectoryStep
from agentic_studio.infra.session import SessionEvent

# 体积闸：全文都在 workspace（workspace-as-state），轨迹只留够分析的量。
_MAX_ARG_CHARS = 300      # 单个字符串参数值
_MAX_RESULT_CHARS = 1000  # 工具结果预览

# 隐私闸：这些 key 的值一律不落盘（DSN/口令/密钥可能出现在工具参数里）。
_SECRET_KEY = re.compile(r"dsn|password|passwd|secret|token|api_?key|credential", re.I)
# 裸 DSN/URL 里的口令：postgres://user:pass@host → postgres://user:***@host
_DSN_PW = re.compile(r"(://[^:/@\s]+:)[^@/\s]+(@)")

_REDACTED = "***"


def _truncate(s: str, limit: int) -> str:
    return s if len(s) <= limit else s[:limit] + f"…(截断 {len(s) - limit} 字)"


def _scrub_value(v: Any) -> Any:
    """对值做脱敏 + 截断（递归进 dict/list）。"""
    if isinstance(v, str):
        return _truncate(_DSN_PW.sub(r"\1***\2", v), _MAX_ARG_CHARS)
    if isinstance(v, dict):
        return _redact_args(v)
    if isinstance(v, list):
        return [_scrub_value(x) for x in v[:20]]  # 长列表只留前 20 项
    return v


def _redact_args(args: dict) -> dict:
    """按 key 脱敏（命中敏感 key 的值直接换掉），其余值脱敏 + 截断。"""
    out: dict[str, Any] = {}
    for k, v in args.items():
        out[k] = _REDACTED if _SECRET_KEY.search(str(k)) else _scrub_value(v)
    return out


class TrajectoryRecorder:
    """把一个会话的事件流落成 trajectory.jsonl（线程安全 append）。"""

    def __init__(self, path: str) -> None:
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        # 续跑/旁路追加时接着已有行号数，否则 index 会从 0 重来、与旧步骤撞车。
        self._index = self._existing_lines()
        self._cur: TrajectoryStep | None = None
        self._tools: dict[str, ToolCall] = {}   # 按 tool_call_id 配对（同名工具可并行/重复）

    def _existing_lines(self) -> int:
        if not self._path.exists():
            return 0
        try:
            with self._path.open("r", encoding="utf-8") as f:
                return sum(1 for line in f if line.strip())
        except OSError:
            return 0

    def record_user(self, text: str) -> None:
        """记录一条 user 输入（即时落盘）。"""
        self._write(TrajectoryStep(index=self._next(), role="user", text=text))

    def record_judgment(self, item_id: str, status: str, note: str = "") -> None:
        """记录一次判断队列裁决 —— 人的高杠杆监督信号（边界二的落点）。

        由 server 的 resolve 端点旁路调用；独立成 step，不依赖当前是否有 assistant 回合在跑。
        """
        self._write(TrajectoryStep(
            index=self._next(),
            role="judgment",
            judgment={"item_id": item_id, "status": status, "note": note},
        ))

    def _key(self, ev: SessionEvent) -> str:
        return ev.tool_call_id or ev.tool_name

    def consume(self, ev: SessionEvent) -> None:
        """消费一个引擎事件，聚合进当前 assistant step。"""
        t = ev.type
        if t == "turn_start":
            self._cur = TrajectoryStep(index=self._next(), role="assistant")
            self._tools = {}
        elif t == "text_delta" and self._cur is not None:
            self._cur.text += ev.text
        elif t == "tool_start" and self._cur is not None:
            tc = ToolCall(name=ev.tool_name, call_id=ev.tool_call_id)
            self._cur.tools.append(tc)
            self._tools[self._key(ev)] = tc
        elif t == "tool_end":
            tc = self._tools.get(self._key(ev))
            if tc is not None:
                tc.is_error = ev.is_error
                args = (ev.data or {}).get("args")
                if isinstance(args, dict) and args:
                    tc.args = _redact_args(args)
                if ev.text:
                    tc.result = _truncate(ev.text, _MAX_RESULT_CHARS)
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
        # `cancelled` 不在此处理：引擎在捕获取消时直接调 end_turn()，
        # 已产出的部分照常落盘（取消不是故障，不写 error）。

    def end_turn(self) -> None:
        """把当前 assistant step 落盘并清空（agent_end / error / cancelled 后调用）。"""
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
