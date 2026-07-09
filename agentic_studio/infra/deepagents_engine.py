"""DeepAgentsSession —— SessionEngine 的 deepagents 实现（架构 §5.1、§11）。

**唯一允许 import deepagents / langgraph / mirage 的业务级文件**（连同同目录其它 infra 适配）。
组装：每 session 一个 Mirage Workspace（隔离 VFS）→ LangchainWorkspace backend →
create_deep_agent（+ checkpointer 做会话线程持久化）。运行用同步 `.stream()`（支线 F）。
"""

from __future__ import annotations

import json
import os
import warnings
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any

from deepagents import create_deep_agent
from langgraph.checkpoint.memory import InMemorySaver
from mirage.resource.disk import DiskResource
from mirage.types import MountMode
from mirage.workspace.workspace import Workspace

from agentic_studio.infra.approval import ApprovalGate, HumanApprovalMiddleware
from agentic_studio.infra.context_offload import ToolResultOffload
from agentic_studio.infra.llm import resolve_model
from agentic_studio.infra.mirage_backend import StudioBackend
from agentic_studio.infra.prompt_cache import AnthropicPromptCache
from agentic_studio.infra.resources import DbHandle, mounts_for
from agentic_studio.infra.session import SessionEvent
from agentic_studio.infra.soft_interrupt import (
    CancelToken,
    Inbox,
    RunCancelled,
    SoftInterruptMiddleware,
)
from agentic_studio.infra.trajectory import TrajectoryRecorder


def make_sqlite_checkpointer(workspace_root: str) -> Any:
    """持久线程态：SqliteSaver 落 `<workspace>/.thread.sqlite`（同 thread_id 跨进程续跑）。

    底层 sqlite 连接由 DeepAgentsSession.close() 统一关闭（checkpointer.conn）。
    langgraph 依赖只出现在 infra（架构 §2.5 支线 E）。
    """
    import sqlite3

    from langgraph.checkpoint.sqlite import SqliteSaver

    Path(workspace_root).mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(
        str(Path(workspace_root) / ".thread.sqlite"), check_same_thread=False
    )
    return SqliteSaver(conn)


def _reasoning_of(msg: Any) -> str:
    """取一条消息里的**思考**增量（不是回答正文）。provider 两种形态：

    - **Anthropic**（adaptive thinking）：content 是 block 列表，思考在 `{"type":"thinking"}`；
      `_text_of` 只认 `type=="text"`，故思考天然不会混进 text_delta。
    - **DeepSeek reasoner 等**：思考在 `additional_kwargs.reasoning_content`。
    """
    ak = getattr(msg, "additional_kwargs", None) or {}
    rc = ak.get("reasoning_content")
    if isinstance(rc, str) and rc:
        return rc
    content = getattr(msg, "content", "")
    if isinstance(content, list):
        parts: list[str] = []
        for blk in content:
            if isinstance(blk, dict) and blk.get("type") == "thinking":
                t = blk.get("thinking")
                if isinstance(t, str) and t:
                    parts.append(t)
        return "".join(parts)
    return ""


def _text_of(content: Any) -> str:
    """从 LangChain 消息 content 取纯文本（str 或 Anthropic content-block 列表）。"""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for blk in content:
            if isinstance(blk, str):
                parts.append(blk)
            elif isinstance(blk, dict) and blk.get("type") == "text":
                parts.append(str(blk.get("text", "")))
        return "".join(parts)
    return ""


class DeepAgentsSession:
    """实现 agentic_studio.infra.session.SessionEngine（同步）。"""

    def __init__(
        self,
        *,
        session_id: str,
        workspace_root: str,
        model: str,
        tools: Sequence[Callable | Any] | None = None,
        skills: list[str] | None = None,
        subagents: Sequence[Any] | None = None,
        system_prompt: str | None = None,
        mount_mode: MountMode = MountMode.EXEC,
        db_registry: list[DbHandle] | None = None,
        skills_mounts: dict[str, str] | None = None,
        checkpointer: Any = None,
        allow_exec: bool = True,
        closers: Sequence[Callable[[], None]] | None = None,
        record_trajectory: bool = True,
        max_steps: int = 60,
        max_cost_usd: float | None = None,
    ) -> None:
        self._sid = session_id
        self._model_spec = model  # 供回合末用量→成本核算（observability，E2）
        Path(workspace_root).mkdir(parents=True, exist_ok=True)
        self._root = workspace_root
        self._db_registry = db_registry or []
        # 持引用而非拷贝：工具工厂会在会话运行中途 append 关闭器（如 plugin 首次取数时
        # 才建的 MetricStore.close）——拷贝会把这些晚注册的关闭器漏掉。
        self._closers: list[Callable[[], None]] = closers if closers is not None else []
        # 一 session 一 Workspace = 隔离 VFS。EXEC 以支持 grep/glob/bash（经 ws.execute）。
        # 挂在 "/"：deepagents 文件工具按根路径写（如 /notes.md），须与挂载点对齐。
        # db_registry：把多个 Postgres 各挂为只读 /db/<alias>（结构/抽样走文件视图）。
        resources: dict[str, Any] = {"/": DiskResource(root=workspace_root)}
        resources.update(mounts_for(self._db_registry))
        # skill/语料源目录（如 /skills、/corpus）**强制只读**（Mirage 按挂载点模式元组）：
        # 这些是仓库/用户资料，且 SKILL.md 是 agent 的 policy——可写=自我修改 policy 的注入面。
        for _vfs, _host in (skills_mounts or {}).items():
            resources[_vfs] = (DiskResource(root=_host), MountMode.READ)
        self._ws = Workspace(
            resources=resources,
            mode=mount_mode,
            session_id=session_id,
        )
        # allow_exec=False：把 deepagents 的 execute 工具在 backend 层禁掉。Mirage 虚拟 shell
        # 含真子进程的 python 执行内建，能读 env/任意磁盘路径 → 可绕过 MetricStore 等安全
        # 中介拿到 DSN/密钥；不需要命令执行的会话（如写作 runtime）必须关掉。
        self._backend = StudioBackend(self._ws, session_id=session_id, allow_exec=allow_exec)
        # DB 的 SQL 通道：run_sql/list_databases 复用 backend 常驻 loop + 各库只读池。
        tool_list: list[Any] = list(tools or [])
        if self._db_registry:
            from agentic_studio.infra.db_tools import make_db_tools

            tool_list += make_db_tools(self._db_registry, self._backend._run)
        self._checkpointer = checkpointer or InMemorySaver()
        # 软中断 inbox：agent 间通信 / 判断队列 / 用户插话在安全点注入（multi-agent.md §2.1）。
        self.inbox = Inbox()
        # 取消令牌：停止按钮 / SSE 断流置位，中间件在安全点（点 D / 点 C）抛 RunCancelled。
        # 没有它，abort 只断流、工作线程仍把整回合跑完（继续烧 token、继续写工作区）。
        self.cancel_token = CancelToken()
        # 预算闸（权限围栏 4 的「预算」侧，此前只有 swarm 深度）。
        self._max_cost_usd = max_cost_usd
        self._spent_usd = 0.0
        # 工具人审闸：常驻中间件，默认透明（gated_tools 空时全放行）；UI 按回合设 approver/emitter。
        self.approval_gate = ApprovalGate()
        if os.environ.get("AS_APPROVAL"):   # 审批模式（默认 off）：审一切工具，走 /agui HITL 往返
            self.approval_gate.gated_tools = {"*"}
        # 上下文管理（context engineering，harness runtime 前沿）：
        # - deepagents 默认 SummarizationMiddleware（窗口 0.85 时摘要历史 + tool-args 截断）——保留。
        # - **ToolResultOffload（本项目新增）**：超阈值工具结果**入历史前**全文落 workspace，
        #   上下文只留预览+read_file 指针（workspace-as-state 的推论；provider 无关、确定性、
        #   不丢真值）。与摘要器互补——它管单条结果体量，摘要器管历史整体。
        # 中间件顺序：审闸最外（先决定放不放行）→ 卸载最内（包实际执行、缩短结果）。
        # 软中断只有 before_model，在 wrap 链里透明。勿重复挂 Summarization（同名与默认冲突）。
        # AnthropicPromptCache 只挂 wrap_model_call（与上面几个 wrap_tool_call 不相干）：
        # 给 tools+system 稳定前缀打缓存断点；非 Anthropic 透传。
        self._agent = create_deep_agent(
            model=resolve_model(model),
            backend=self._backend,
            tools=tool_list,
            skills=skills,
            subagents=list(subagents) if subagents else None,
            system_prompt=system_prompt,
            middleware=[
                AnthropicPromptCache(),
                SoftInterruptMiddleware(self.inbox, self.cancel_token),
                HumanApprovalMiddleware(self.approval_gate),
                ToolResultOffload(workspace_root),
            ],
            checkpointer=self._checkpointer,
        )
        # recursion_limit = 每回合图步数硬顶（防跑飞的 agent 无限自循环）。LangGraph 默认 25，
        # 对带工具的长任务偏紧；显式设为 max_steps，并让它成为一道可调的闸而非隐式默认。
        self._config: dict[str, Any] = {
            "configurable": {"thread_id": session_id},
            "recursion_limit": max_steps,
        }
        # 决策轨迹记录（roadmap E1）：落 workspace/trajectory.jsonl，喂证伪实验与未来学习。
        self._recorder = (
            TrajectoryRecorder(str(Path(workspace_root) / "trajectory.jsonl"))
            if record_trajectory else None
        )

    @property
    def session_id(self) -> str:
        return self._sid

    def history(self) -> list[dict[str, str]]:
        """本线程的可见对话历史（持久 checkpointer 续跑后供 UI 恢复展示）。

        只取 human/ai 的可见文本（[{role: user|assistant, content}]）；
        纯工具调用的 AI 消息与 tool 消息跳过。经编译图的公开 get_state 读，
        不解析 checkpoint 存储格式（channel 值在 writes 表，直读会拿到空值）。
        """
        snap = self._agent.get_state(self._config)
        out: list[dict[str, str]] = []
        for m in (snap.values or {}).get("messages") or []:
            role = {"human": "user", "ai": "assistant"}.get(getattr(m, "type", ""))
            text = _text_of(getattr(m, "content", ""))
            if role and text.strip():
                out.append({"role": role, "content": text})
        return out

    def post_message(self, text: str, *, urgent: bool = False, source: str = "") -> None:
        """把消息排进本会话 inbox，下次模型调用前注入（软中断，见 infra/soft_interrupt）。"""
        self.inbox.post(text, urgent=urgent, source=source)

    def cancel(self) -> None:
        """请求停止当前回合。在下一个安全点（模型调用前 / 工具执行前）生效。"""
        self.cancel_token.cancel()

    @property
    def spent_usd(self) -> float:
        """本会话累计成本（预算闸与 UI 用）。"""
        return self._spent_usd

    def prompt(self, message: str) -> Iterator[SessionEvent]:
        rec = self._recorder
        if rec is not None:
            rec.record_user(message)

        def emit(ev: SessionEvent) -> SessionEvent:
            # 旁路记录轨迹（roadmap E1），再原样产出给调用方。
            if rec is not None:
                rec.consume(ev)
            return ev

        # 预算闸：超额则**拒绝开新回合**（事后记账 → 事前 enforcement）。
        if self._max_cost_usd is not None and self._spent_usd >= self._max_cost_usd:
            spent, cap = self._spent_usd, self._max_cost_usd
            yield emit(SessionEvent(
                type="error",
                text=f"会话预算已用尽（已花 ${spent:.4f} / 上限 ${cap:.4f}）",
            ))
            return

        self.cancel_token.reset()   # 新回合开始，清掉上一回合遗留的取消标志
        yield emit(SessionEvent(type="turn_start"))
        agent_input = {"messages": [{"role": "user", "content": message}]}
        started_tools: set[str] = set()
        args_buf: dict = {}     # 累积 tool args，按 index 键（续传分片无 id/name）
        id_to_key: dict = {}    # 真 tool_call_id → 累积键（首片带 id 时登记）
        key_to_cid: dict = {}   # 累积键 → 真 tool_call_id（供续传片流式转发 args 时定位）
        usage_in = usage_out = 0  # 回合内跨模型调用累计用量（观测/成本闭环，E2）
        # 兜底：万一其它 backend 方法（grep_raw/glob_info）也触发弃用告警，统一压住。
        # 主因 ls_info 已由 StudioBackend 用新名 ls 根治。
        warnings.simplefilter("ignore")
        try:
            for stream_mode, chunk in self._agent.stream(
                agent_input, config=self._config, stream_mode=["messages", "updates"]
            ):
                if stream_mode == "messages":
                    msg, _meta = chunk
                    kind = type(msg).__name__
                    # 助手文本增量。ToolMessage 的 content 是工具结果、不是助手说的话——
                    # 它已经在下面经 tool_end.text 单独出给前端；这里必须排除 ToolMessage，
                    # 否则同一段工具输出会被误标成"助手说的话"，在 UI 上重复出现两遍。
                    if kind != "ToolMessage":
                        # 思考先于正文出（模型先想后说）；两者分流，思考不混进 text_delta。
                        rdelta = _reasoning_of(msg)
                        if rdelta:
                            yield emit(SessionEvent(type="reasoning_delta", text=rdelta))
                        delta = _text_of(getattr(msg, "content", ""))
                        if delta:
                            yield emit(SessionEvent(type="text_delta", text=delta))
                    # 工具调用：按 index 累积 args（续传分片只有 index+args、无 id/name；
                    # 用 id 当键会丢续传片 → 大 figure 拼不全 → 前端卡"绘制中…"）。
                    for tc in getattr(msg, "tool_call_chunks", None) or []:
                        idx = tc.get("index")
                        cid = tc.get("id")
                        key = idx if idx is not None else (cid or tc.get("name"))
                        if key is None:
                            continue
                        delta_args = tc.get("args") or ""
                        args_buf[key] = args_buf.get(key, "") + delta_args
                        if cid:
                            id_to_key[cid] = key
                            key_to_cid[key] = cid
                        name = tc.get("name")
                        if name and cid and cid not in started_tools:
                            started_tools.add(cid)
                            yield emit(SessionEvent(
                                type="tool_start", tool_name=name, tool_call_id=str(cid)))
                        # 流式转发 args 增量 → 前端在工具执行期间就看到目标（不必等 tool_end）
                        rcid = key_to_cid.get(key)
                        if delta_args and rcid:
                            yield emit(SessionEvent(
                                type="tool_args", tool_call_id=str(rcid), text=delta_args))
                    # 工具结果：按 真id→累积键 取回完整 args（供前端生成式渲染，如 plot 内联出图）
                    if kind == "ToolMessage":
                        tcid = getattr(msg, "tool_call_id", "")
                        raw = args_buf.get(id_to_key.get(tcid, tcid), "")
                        try:
                            parsed = json.loads(raw) if raw else {}
                        except (ValueError, TypeError):
                            parsed = {}
                        yield emit(SessionEvent(
                            type="tool_end",
                            tool_name=getattr(msg, "name", ""),
                            tool_call_id=str(tcid),
                            text=_text_of(getattr(msg, "content", "")),  # 工具结果 → 前端 result
                            is_error=getattr(msg, "status", "") == "error",
                            data={"args": parsed} if isinstance(parsed, dict) else {},
                        ))
                # "updates" 模式：取每个节点产出的**完整** AIMessage 的 usage_metadata 累计
                # （langchain 已把流式聚合成最终消息，用量准确；跨回合内多次模型调用求和）。
                elif stream_mode == "updates" and isinstance(chunk, dict):
                    for upd in chunk.values():
                        for m in (upd.get("messages") if isinstance(upd, dict) else None) or []:
                            um = getattr(m, "usage_metadata", None)
                            if isinstance(um, dict):
                                usage_in += int(um.get("input_tokens") or 0)
                                usage_out += int(um.get("output_tokens") or 0)
        except RunCancelled as stop:  # 用户在安全点停止 —— 不是故障，出 cancelled 而非 error
            yield emit(SessionEvent(type="cancelled", text=str(stop)))
            if rec is not None:
                rec.end_turn()
            return
        except Exception as exc:  # noqa: BLE001 —— 顶层把异常转成 error 事件，不吞
            yield emit(SessionEvent(type="error", text=f"{type(exc).__name__}: {exc}"))
            if rec is not None:
                rec.end_turn()
            return
        finally:
            self.cancel_token.reset()   # 回合收尾必清，避免污染下一回合
        if usage_in or usage_out:  # 回合末用量→成本核算（观测/成本闭环，E2）
            from agentic_studio.infra.providers import catalog
            cost = catalog.estimate_cost(self._model_spec, usage_in, usage_out)
            if cost:
                self._spent_usd += cost
            yield emit(SessionEvent(type="usage", data={
                "model": self._model_spec, "input": usage_in, "output": usage_out,
                "cost": cost, "spent": self._spent_usd,
            }))
        yield emit(SessionEvent(type="agent_end"))

    async def aprompt(self, message: str) -> Any:
        """异步驱动一回合：工作线程跑同步 `prompt()`，事件经队列桥回 async 消费方（async 生成器）。

        集中 server/swarm/fanout 各自手搓的"工作线程驱动同步引擎"绕行（§7 #8 症状）：
        引擎仍同步、并发上限不变，但绕行收敛到一处、可测。`asyncio.run` 嵌套问题由此天然回避
        （引擎在工作线程跑，不在调用方事件循环里）。
        """
        import asyncio
        import threading

        loop = asyncio.get_running_loop()
        queue: asyncio.Queue = asyncio.Queue()
        done = object()

        # HITL：审闸命中 gated 工具时经此把 approval_request 推进 SSE 流（前端渲权限卡）。
        gate = getattr(self, "approval_gate", None)

        def _emit_approval(req_id: str, name: str, args: dict) -> None:
            loop.call_soon_threadsafe(queue.put_nowait, SessionEvent(
                type="approval_request",
                data={"req_id": req_id, "name": name, "args": args}))

        if gate is not None:
            gate.set_emitter(_emit_approval)

        def worker() -> None:
            try:
                for ev in self.prompt(message):
                    loop.call_soon_threadsafe(queue.put_nowait, ev)
            except Exception as exc:  # noqa: BLE001 —— 转 error 事件，不吞、不崩
                loop.call_soon_threadsafe(
                    queue.put_nowait,
                    SessionEvent(type="error", text=f"{type(exc).__name__}: {exc}"),
                )
            finally:
                if gate is not None:
                    gate.set_emitter(None)  # 回合结束清空 emitter（下回合重设）
                loop.call_soon_threadsafe(queue.put_nowait, done)

        threading.Thread(target=worker, daemon=True, name=f"aprompt-{self._sid}").start()
        finished = False
        try:
            while True:
                ev = await queue.get()
                if ev is done:
                    finished = True
                    return
                yield ev
        finally:
            # 消费方提前离场（SSE 断流 / 任务取消 / 客户端 abort）→ 必须通知工作线程停下。
            # 否则它会把整回合跑完：继续烧 token、继续写工作区，结果还落进 checkpointer。
            if not finished:
                stop = getattr(self, "cancel", None)   # stub 借调本方法时可无 cancel
                if stop is not None:
                    stop()

    def snapshot(self, path: str) -> None:
        # 工作区文件已在 DiskResource(root) 落盘；此处补打包会话线程态（checkpointer）。
        # v0.1：InMemorySaver 不跨进程；持久 checkpointer（如 sqlite）留待 §10 开放项。
        # Mirage snapshot 打包工作区：
        import asyncio

        snap = getattr(self._ws, "snapshot", None)
        if snap is not None:
            asyncio.run(snap(path))

    def close(self) -> None:
        import asyncio
        import inspect

        # 先关各库的只读连接池（须在 backend 常驻 loop 停掉之前，经同一 loop 提交）。
        for h in self._db_registry:
            try:
                self._backend._run(h.resource.accessor.close())
            except Exception:
                pass
        # 调用方注册的资源关闭器（如各 plugin 的 MetricStore 连接）。
        for c in self._closers:
            try:
                c()
            except Exception:
                pass
        # 持久 checkpointer 的底层连接（SqliteSaver.conn；InMemorySaver 无此属性，跳过）。
        conn = getattr(self._checkpointer, "conn", None)
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
        try:
            closer = getattr(self._ws, "close", None) or getattr(self._ws, "aclose", None)
            if closer is not None:
                if inspect.iscoroutinefunction(closer):
                    asyncio.run(closer())
                else:
                    closer()
        except Exception:
            pass
        try:
            self._backend.shutdown()
        except Exception:
            pass
