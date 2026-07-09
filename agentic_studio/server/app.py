"""本地引擎 API —— Tauri(Rust) 壳 ↔ Python 引擎(deepagents/LangGraph) 的边界。

设计要点（architecture.md §12 隔离边界 / harness.md §21 装配 的网络化落点）：
- REST 暴露**资源**：能力/plugin、会话列表与创建、workspace 文件树与读取。
- WebSocket 跑**一回合**：流式回 token / 工具事件（P3 在此协议上加 permission 往返）。
- 引擎是**进程内同步**的（Mirage 内部 `asyncio.run` + monkeypatch `open`）：每回合在**工作线程**
  里驱动 `engine.prompt()`，经线程安全队列把事件转回 WS；**绝不**在 FastAPI 事件循环里直接跑
  引擎（否则 asyncio.run 嵌套报错，见 infra/session.py 注释）。
- 只听本地回环；deepagents 仅经 `session/build` 间接出现，不破坏 infra 隔离纪律。
"""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import (
    FastAPI,
    File,
    HTTPException,
    Request,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel

from agentic_studio.core.unit import SessionSpec
from agentic_studio.infra.session import SessionEvent
from agentic_studio.infra.sources import prepare_source
from agentic_studio.session.build import build, reconfigure_session

# 文件树里不向前端暴露的内部产物。
_HIDDEN_FILES = {".thread.sqlite"}
# 当作二进制（不读文本）的后缀；图片/PDF 经 /raw 取。
_BINARY_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".pdf"}


def resolve_units(skills_root: str) -> tuple[list[str], list[str]]:
    """注册表里**可挂载**单位名（叶子能力 + workflow driver，如 grounded-writing）+ 可见 plugin 名。

    口径 = `reg.mountable()`：排除 building-block 编排原语（agent_facing=False，只能被 workflow
    组合、不能直接挂进会话）。供 /capabilities 端点与默认挂载集。
    """
    from agentic_studio.core.unit import UnitKind
    from agentic_studio.workflows.chat_runtime import build_unit_registry

    reg = build_unit_registry(skills_root)
    caps = [m.name for m in reg.mountable()]
    plugins = [m.name for m in reg.list(UnitKind.PLUGIN)]
    return caps, plugins


class _Engine:
    """一个打开的会话引擎 + 串行化锁（同会话一次只跑一回合）。"""

    def __init__(
        self,
        engine: Any,
        model: str,
        capabilities: list[str],
        spec: SessionSpec,
        mcp: list[dict] | None = None,
    ) -> None:
        self.engine = engine
        self.model = model
        self.capabilities = capabilities  # 基础能力（不含 MCP 动态能力名）
        self.spec = spec  # 持有 SessionSpec → 支持资源热加载（reconfigure）
        self.mcp = mcp or []  # 本会话挂的 MCP 服务器配置 [{name,command,args}]
        self.lock = threading.Lock()


class SessionManager:
    """持有打开的 SessionEngine（每 session_id 一个；懒建、缓存、统一关闭）。"""

    def __init__(self, base_dir: str, skills_root: str, default_model: str) -> None:
        self.base_dir = base_dir
        self.skills_root = skills_root
        self.default_model = default_model
        self._open: dict[str, _Engine] = {}
        self._guard = threading.Lock()

    def workspace_for(self, sid: str) -> str:
        return str(Path(self.base_dir) / f"write-{sid}")

    def peek(self, sid: str) -> _Engine | None:
        """取**已打开**的会话（不新建）。停止/插话是对运行中会话的操作，
        不该为了操作它而装配一个新引擎（那会白建一个还停不到正在跑的那个）。"""
        with self._guard:
            return self._open.get(sid)

    def _registry_for(self, mcp: list[dict]) -> Any:
        """基础注册表 + 本会话的 MCP 服务器（注册为能力，供 build 解析其工具）。"""
        from agentic_studio.infra.mcp_adapter import register_mcp_stdio
        from agentic_studio.workflows.chat_runtime import build_unit_registry

        reg = build_unit_registry(self.skills_root)
        for c in mcp:
            register_mcp_stdio(
                reg, c["name"], c["command"], c.get("args"),
                description=c.get("description", f"MCP: {c['name']}"), override=True,
            )
        return reg

    @staticmethod
    def _units(base_caps: list[str], mcp: list[dict]) -> list[str]:
        return list(base_caps) + [c["name"] for c in mcp]

    def open(
        self,
        sid: str,
        *,
        model: str | None = None,
        capabilities: list[str] | None = None,
        corpus: str | None = None,
    ) -> _Engine:
        """取已开会话；没有/配置变了则重建（同 session_id → SqliteSaver 续线程不断）。"""
        caps = capabilities or resolve_units(self.skills_root)[0]
        mdl = model or self.default_model
        with self._guard:
            holder = self._open.get(sid)
            if holder is not None:
                same_model = model is None or holder.model == mdl
                same_caps = capabilities is None or holder.capabilities == caps
                if same_model and same_caps:
                    return holder
                stale = self._open.pop(sid)
            else:
                stale = None
        if stale is not None:
            try:
                stale.engine.close()
            except Exception:  # noqa: BLE001
                pass
        spec = SessionSpec(
            session_id=sid, workspace_root=self.workspace_for(sid),
            units=list(caps), model=mdl, corpus_dir=corpus,
            # execute opt-in：AS_ALLOW_EXEC=1 才开 shell（默认禁，子进程可读密钥）
            allow_exec=os.environ.get("AS_ALLOW_EXEC") == "1",
        )
        engine = build(spec, skills_root=self.skills_root)
        holder = _Engine(engine, mdl, caps, spec, mcp=[])
        with self._guard:
            self._open[sid] = holder
            return holder

    def _rebuild(self, sid: str, *, base_caps: list[str], model: str, mcp: list[dict]) -> _Engine:
        """以新 (base_caps, model, mcp) 重建，保留 mounts/db/corpus；关旧 + 续线程。锁内。"""
        holder = self.open(sid)
        with holder.lock:
            reg = self._registry_for(mcp)
            new_spec = holder.spec.model_copy(
                update={"units": self._units(base_caps, mcp), "model": model}
            )
            try:
                holder.engine.close()
            except Exception:  # noqa: BLE001
                pass
            engine = build(new_spec, skills_root=self.skills_root, registry=reg)
            new_holder = _Engine(engine, model, list(base_caps), new_spec, mcp=mcp)
        with self._guard:
            self._open[sid] = new_holder
        return new_holder

    def set_config(
        self, sid: str, *, capabilities: list[str] | None = None, model: str | None = None
    ) -> _Engine:
        """切换基础能力 / 模型（保留资源 + MCP）。"""
        holder = self.open(sid)
        return self._rebuild(
            sid,
            base_caps=capabilities if capabilities is not None else holder.capabilities,
            model=model or holder.model,
            mcp=holder.mcp,
        )

    def set_mcp(self, sid: str, mcp: list[dict]) -> _Engine:
        """设置本会话的 MCP 服务器集（保留能力/模型/资源）。"""
        holder = self.open(sid)
        return self._rebuild(sid, base_caps=holder.capabilities, model=holder.model, mcp=mcp)

    def reconfigure(self, sid: str, **delta: Any) -> _Engine:
        """资源热加载/卸载：reconfigure_session（关旧+重建+续线程），保留能力/MCP。锁内。"""
        holder = self.open(sid)
        with holder.lock:
            new_spec, new_engine = reconfigure_session(
                holder.engine, holder.spec, skills_root=self.skills_root,
                registry=self._registry_for(holder.mcp), **delta,
            )
            new_holder = _Engine(
                new_engine, holder.model, holder.capabilities, new_spec, mcp=holder.mcp
            )
        with self._guard:
            self._open[sid] = new_holder
        return new_holder

    def get(self, sid: str) -> _Engine | None:
        return self._open.get(sid)

    def close(self, sid: str) -> None:
        with self._guard:
            holder = self._open.pop(sid, None)
        if holder is not None:
            try:
                holder.engine.close()
            except Exception:  # noqa: BLE001
                pass

    def close_all(self) -> None:
        for sid in list(self._open):
            self.close(sid)


_SID_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_DSN_PW = re.compile(r"(://[^:/@]+:)[^@]*(@)")


def _mask_dsn(dsn: str) -> str:
    """postgres://user:pass@host/db → postgres://user:***@host/db（不向 UI 泄露口令）。"""
    return _DSN_PW.sub(r"\1***\2", dsn)


def _mount_kind(target: str, loaded_root: Path) -> str:
    """挂载项类型（供 UI 分组）：在 workspace/loaded 下=远程(拉取)；否则本地文件夹/文件。"""
    p = Path(target)
    try:
        if str(p.resolve()).startswith(str(loaded_root.resolve())):
            return "remote"
    except (OSError, ValueError):
        pass
    return "file" if p.is_file() else "folder"


class CreateSession(BaseModel):
    session_id: str
    title: str = ""
    model: str | None = None
    capabilities: list[str] | None = None


class MountResource(BaseModel):
    source: str  # 文件夹/文件路径、http(s) URL、git 仓库、或 postgres DSN
    name: str | None = None


class PickRequest(BaseModel):
    kind: str = "folder"  # "folder" | "file"


class InterruptMessage(BaseModel):
    text: str
    urgent: bool = False


class SessionConfig(BaseModel):
    capabilities: list[str] | None = None
    model: str | None = None


class McpServer(BaseModel):
    name: str
    command: str
    args: list[str] | None = None
    description: str | None = None


class PatchSession(BaseModel):
    title: str


class JudgmentResolve(BaseModel):
    status: str = "resolved"  # resolved | dismissed | open
    note: str = ""


class ApproveDecision(BaseModel):
    req_id: str
    decision: str = "deny"  # allow | deny（HITL 权限裁决）


class RunSwarm(BaseModel):
    session_id: str
    task: str
    model: str | None = None
    capabilities: list[str] | None = None
    max_depth: int = 5


def create_app(*, base_dir: str, skills_root: str, default_model: str) -> FastAPI:
    """装配引擎 API。base_dir = 会话工作区根（每会话一个 write-<id> 子目录）。"""
    from agentic_studio import __version__
    from agentic_studio.infra.session_registry import list_sessions, write_session_meta

    mgr = SessionManager(base_dir, skills_root, default_model)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        mgr.close_all()

    app = FastAPI(title="agentic-studio engine API", version=__version__, lifespan=lifespan)
    # 本地桌面壳调用：放开 CORS（仅监听回环，非公网服务）。
    app.add_middleware(
        CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"]
    )
    app.state.manager = mgr

    def _safe_path(sid: str, rel: str) -> tuple[Path, Path]:
        """把相对路径夹在该会话 workspace 内（防越界读盘）。"""
        root = Path(mgr.workspace_for(sid)).resolve()
        target = (root / (rel or "")).resolve()
        if target != root and root not in target.parents:
            raise HTTPException(status_code=400, detail="path escapes workspace")
        return root, target

    def _safe_sid(sid: str) -> str:
        if not _SID_RE.match(sid):
            raise HTTPException(status_code=400, detail="invalid session id")
        return sid

    @app.get("/health")
    def health() -> dict:
        return {"ok": True, "version": __version__}

    @app.get("/capabilities")
    def capabilities() -> dict:
        caps, plugins = resolve_units(skills_root)
        return {"capabilities": caps, "plugins": plugins}

    @app.get("/models")
    def models() -> dict:
        """模型目录（快速切换用）：id · tier · 是否持有 key（供设置下拉）。"""
        from agentic_studio.infra.providers import catalog

        return {"models": [
            {"id": m.id, "tier": m.tier, "available": catalog.is_available(m)}
            for m in catalog.list_models()
        ]}

    @app.get("/skills")
    def skills() -> dict:
        """全部功能单位（能力 / 工作流 / 领域 plugin）+ 类别 + 描述，供 skill/plugin 管理面板。"""
        from agentic_studio.core.unit import UnitKind
        from agentic_studio.workflows.chat_runtime import build_unit_registry

        reg = build_unit_registry(skills_root)
        units = [
            {"name": m.name, "kind": str(kind), "description": m.description}
            for kind in (UnitKind.CAPABILITY, UnitKind.WORKFLOW, UnitKind.PLUGIN)
            for m in reg.list(kind)
        ]
        return {"units": units}

    @app.get("/sessions")
    def sessions() -> dict:
        return {"sessions": list_sessions(base_dir)}

    @app.post("/sessions")
    def create_session(body: CreateSession) -> dict:
        ws = mgr.workspace_for(body.session_id)
        caps = body.capabilities or resolve_units(skills_root)[0]
        write_session_meta(ws, body.session_id, title=body.title, plugin=",".join(caps))
        return {"session_id": body.session_id, "workspace": ws, "capabilities": caps}

    @app.get("/sessions/{sid}/files")
    def files(sid: str, path: str = "") -> dict:
        root, p = _safe_path(sid, path)
        if not p.exists():
            return {"type": "missing"}
        if p.is_dir():
            entries = [
                {
                    "name": c.name,
                    "dir": c.is_dir(),
                    "size": c.stat().st_size if c.is_file() else None,
                }
                for c in sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name))
                if c.name not in _HIDDEN_FILES
            ]
            rel = "" if p == root else str(p.relative_to(root))
            return {"type": "dir", "path": rel, "entries": entries}
        suffix = p.suffix.lower()
        if suffix in _BINARY_SUFFIXES:
            return {"type": "binary", "suffix": suffix, "size": p.stat().st_size}
        try:
            return {"type": "text", "suffix": suffix, "text": p.read_text(encoding="utf-8")}
        except UnicodeDecodeError:
            return {"type": "binary", "suffix": suffix, "size": p.stat().st_size}

    @app.get("/sessions/{sid}/raw")
    def raw(sid: str, path: str) -> FileResponse:
        _root, p = _safe_path(sid, path)
        return FileResponse(str(p))

    @app.post("/sessions/{sid}/judgments/{item_id}")
    def resolve_judgment(sid: str, item_id: str, body: JudgmentResolve) -> dict:
        """处置一条判断项（resolved / dismissed / open）——飞行员驾舱的人裁决落盘。

        确定性文件写（judgment_queue.json 的 status 流转 + 重写 md 视图），不触发 agent/LLM，
        无中断往返/死锁风险，故可安全暴露（区别于 HITL 审批往返）。
        """
        from agentic_studio.infra.trajectory import TrajectoryRecorder
        from agentic_studio.workflows import grounded_brief as gb

        ws = mgr.workspace_for(_safe_sid(sid))
        try:
            hit = gb.set_judgment_status(ws, item_id, body.status, body.note)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        # 人的裁决是轨迹里最高价值的监督信号之一（边界二的落点）——旁路补记，别丢。
        # 用独立 recorder 追加：裁决可能发生在没有会话在跑的时候（recorder 会接着已有行号）。
        try:
            TrajectoryRecorder(str(Path(ws) / "trajectory.jsonl")).record_judgment(
                hit["id"], hit["status"], body.note or ""
            )
        except OSError:  # 轨迹是旁路观测，写不动不该让裁决失败
            pass
        return {"id": hit["id"], "status": hit["status"]}

    @app.post("/sessions/{sid}/approve")
    def approve(sid: str, body: ApproveDecision) -> dict:
        """HITL 裁决：前端对 approval_request 回 allow/deny → 解阻塞审闸（120s 内有效）。"""
        h = mgr.open(_safe_sid(sid))
        ok = h.engine.approval_gate.resolve(body.req_id, body.decision == "allow")
        return {"resolved": ok}

    @app.get("/sessions/{sid}/digest")
    def session_digest(sid: str) -> dict:
        """会话观测摘要（回合/工具/错误率/token/成本）——消费 trajectory.jsonl（E1→E2）。"""
        from agentic_studio.eval.metrics import digest_from_workspace

        return digest_from_workspace(mgr.workspace_for(_safe_sid(sid))).model_dump()

    @app.get("/sessions/{sid}/skills")
    def session_skills(sid: str) -> dict:
        """技能面板数据：内置能力/工作流/plugin + 本会话自造/加载的 skill（workspace/skills）。"""
        from agentic_studio.core.unit import UnitKind
        from agentic_studio.workflows.chat_runtime import build_unit_registry

        reg = build_unit_registry(skills_root)
        builtin = [
            {"name": m.name, "kind": m.kind.value, "description": m.description}
            for k in (UnitKind.CAPABILITY, UnitKind.WORKFLOW, UnitKind.PLUGIN)
            for m in reg.list(k)
            if k is not UnitKind.CAPABILITY or m.agent_facing  # building-block 原语不列
        ]
        session: list[dict] = []
        sdir = Path(mgr.workspace_for(_safe_sid(sid))) / "skills"
        if sdir.is_dir():
            for d in sorted(p for p in sdir.iterdir() if (p / "SKILL.md").is_file()):
                desc = ""
                for ln in (d / "SKILL.md").read_text(encoding="utf-8").splitlines():
                    if ln.startswith("description:"):
                        desc = ln.split(":", 1)[1].strip()
                        break
                session.append({"name": d.name, "description": desc})
        return {"builtin": builtin, "session": session}

    @app.delete("/sessions/{sid}/skills/{name}")
    def delete_session_skill(sid: str, name: str) -> dict:
        """删除一个**会话**自造/加载的 skill（内置不可删；路径受限于 workspace/skills）。"""
        import shutil

        base = (Path(mgr.workspace_for(_safe_sid(sid))) / "skills").resolve()
        d = (base / name).resolve()
        if not (d.is_relative_to(base) and d.is_dir()):
            raise HTTPException(status_code=404, detail=f"无此会话技能：{name}")
        shutil.rmtree(d, ignore_errors=True)
        return {"deleted": name}

    @app.get("/sessions/{sid}/resources")
    def list_resources(sid: str) -> dict:
        """该会话已挂资源：挂载点 + DB alias（口令脱敏）+ corpus。"""
        spec = mgr.open(_safe_sid(sid)).spec
        loaded = Path(mgr.workspace_for(_safe_sid(sid))) / "loaded"
        return {
            "mounts": [
                {"prefix": k, "target": v, "kind": _mount_kind(v, loaded)}
                for k, v in spec.mounts.items()
            ],
            "db": [{"alias": a, "dsn": _mask_dsn(d)} for a, d in spec.db_specs],
            "corpus": spec.corpus_dir,
        }

    @app.post("/sessions/{sid}/resources")
    def mount_resource_ep(sid: str, body: MountResource) -> dict:
        """挂载资源（文件夹/文件、URL、git、postgres DSN）→ 热重配、续线程不断。"""
        s = _safe_sid(sid)
        delta = prepare_source(body.source, workspace_root=mgr.workspace_for(s), name=body.name)
        mgr.reconfigure(s, **delta)
        return list_resources(s)

    @app.post("/sessions/{sid}/cancel")
    def cancel_run(sid: str) -> dict:
        """停止当前回合：置取消令牌，引擎在下一个安全点（模型调用前 / 工具执行前）抛 RunCancelled。

        没打开的会话 = 没有在跑的回合，不新建引擎（peek 而非 open）。
        """
        h = mgr.peek(_safe_sid(sid))
        if h is None:
            return {"ok": False, "reason": "session not open"}
        h.engine.cancel()
        return {"ok": True}

    @app.post("/sessions/{sid}/interrupt")
    def interrupt_run(sid: str, body: InterruptMessage) -> dict:
        """把一句话注入**运行中**的会话（软中断注入点 D：下次模型调用前合并进 messages）。

        这是"用户是低频采样控制器"的入口之一——不必等回合跑完才能纠偏。
        """
        if not body.text.strip():
            return {"ok": False, "reason": "empty"}
        h = mgr.peek(_safe_sid(sid))
        if h is None:
            return {"ok": False, "reason": "session not open"}
        h.engine.post_message(body.text.strip(), urgent=body.urgent, source="user")
        return {"ok": True}

    @app.post("/pick")
    def pick_path(body: PickRequest) -> dict:
        """本机原生文件/文件夹选择框（引擎在用户机上）→ 返回绝对路径，前端据此挂载。

        取代"手输路径"：点「+」的文件夹/文件 → 弹系统选择框。仅 Windows；其它平台返回 null。
        """
        import subprocess
        import sys

        if sys.platform != "win32":
            return {"path": None}
        if body.kind == "file":
            dlg = (
                "$f=New-Object System.Windows.Forms.OpenFileDialog;"
                "if($f.ShowDialog() -eq 'OK'){[Console]::Out.Write($f.FileName)}"
            )
        else:
            dlg = (
                "$f=New-Object System.Windows.Forms.FolderBrowserDialog;"
                "if($f.ShowDialog() -eq 'OK'){[Console]::Out.Write($f.SelectedPath)}"
            )
        ps = "Add-Type -AssemblyName System.Windows.Forms;" + dlg
        try:
            out = subprocess.run(
                ["powershell", "-NoProfile", "-STA", "-Command", ps],
                capture_output=True,
                text=True,
                timeout=180,
            )
            path = (out.stdout or "").strip()
            return {"path": path or None}
        except Exception:  # noqa: BLE001 —— 取消/超时/无 GUI 都视作未选
            return {"path": None}

    @app.delete("/sessions/{sid}/resources")
    def unmount_resource_ep(sid: str, prefix: str) -> dict:
        """卸载：/loaded/* 挂载点 → remove_mounts；/db/<alias> 或裸 alias → remove_db。"""
        s = _safe_sid(sid)
        if prefix.startswith("/db/"):
            delta: dict = {"remove_db": [prefix[len("/db/") :]]}
        elif prefix.startswith("/"):
            delta = {"remove_mounts": [prefix]}
        else:
            delta = {"remove_db": [prefix]}
        mgr.reconfigure(s, **delta)
        return list_resources(s)

    @app.get("/sessions/{sid}/config")
    def get_config(sid: str) -> dict:
        """会话当前基础能力 + 模型 + 全部可选能力（供设置面板开关）。"""
        h = mgr.open(_safe_sid(sid))
        caps_all, _ = resolve_units(skills_root)
        return {"capabilities": h.capabilities, "model": h.model, "available": caps_all}

    @app.patch("/sessions/{sid}/config")
    def set_config_ep(sid: str, body: SessionConfig) -> dict:
        """切换基础能力 / 模型（保留资源 + MCP）→ 重建、续线程。"""
        h = mgr.set_config(_safe_sid(sid), capabilities=body.capabilities, model=body.model)
        return {"capabilities": h.capabilities, "model": h.model}

    @app.get("/sessions/{sid}/mcp")
    def list_mcp(sid: str) -> dict:
        return {"mcp": mgr.open(_safe_sid(sid)).mcp}

    @app.post("/sessions/{sid}/mcp")
    def add_mcp(sid: str, body: McpServer) -> dict:
        """挂一个 MCP 服务器（stdio：command + args）→ 注册为能力、重建。同名覆盖。"""
        s = _safe_sid(sid)
        cur = mgr.open(s).mcp
        nxt = [m for m in cur if m["name"] != body.name] + [body.model_dump(exclude_none=True)]
        return {"mcp": mgr.set_mcp(s, nxt).mcp}

    @app.delete("/sessions/{sid}/mcp")
    def remove_mcp(sid: str, name: str) -> dict:
        s = _safe_sid(sid)
        cur = mgr.open(s).mcp
        return {"mcp": mgr.set_mcp(s, [m for m in cur if m["name"] != name]).mcp}

    @app.get("/sessions/{sid}/history")
    def history(sid: str) -> dict:
        """会话可见对话历史（续跑后供 UI 回放）。同步端点跑在 threadpool，
        引擎构造里的 asyncio.run 在此线程安全。"""
        holder = mgr.open(_safe_sid(sid))
        return {"history": holder.engine.history()}

    @app.patch("/sessions/{sid}")
    def rename_session(sid: str, body: PatchSession) -> dict:
        ws = mgr.workspace_for(_safe_sid(sid))
        if not Path(ws).is_dir():
            raise HTTPException(status_code=404, detail="no such session")
        write_session_meta(ws, sid, title=body.title)
        return {"session_id": sid, "title": body.title}

    @app.delete("/sessions/{sid}")
    def delete_session(sid: str) -> dict:
        """关闭会话并删除其 workspace（含稿件/证据/线程态）。不可逆。"""
        mgr.close(_safe_sid(sid))
        ws = Path(mgr.workspace_for(sid))
        if ws.is_dir():
            shutil.rmtree(ws, ignore_errors=True)
        return {"deleted": sid}

    @app.post("/sessions/{sid}/attach")
    async def attach(sid: str, file: UploadFile = File(...)) -> dict:
        """把文件存进 workspace 的 attachments/（落在 VFS `/attachments/<name>`，
        agent 经 read_file 即可阅读）。返回供前端插入消息的 VFS 路径（§7 @文件）。"""
        root = Path(mgr.workspace_for(_safe_sid(sid)))
        adir = root / "attachments"
        adir.mkdir(parents=True, exist_ok=True)
        name = Path(file.filename or "file").name  # 只取文件名，防路径穿越
        dest = adir / name
        dest.write_bytes(await file.read())
        return {"path": f"/attachments/{name}", "name": name, "size": dest.stat().st_size}

    @app.post("/swarm")
    def run_swarm(body: RunSwarm) -> dict:
        """跑一个 swarm 到完成（coordinator 可 spawn 子 agent 协作），返回汇总报告 + 成员 + plan。

        同步端点跑在 threadpool（引擎构造的 asyncio.run 在此线程安全；不在事件循环里直接驱动）。
        run-to-completion 版（C2 第一步）：长任务前端转圈即可；WS 流式为后续增强。
        """
        from agentic_studio.infra.swarm import SwarmRuntime

        caps = body.capabilities or resolve_units(skills_root)[0]
        rt = SwarmRuntime(
            base_dir=base_dir, skills_root=skills_root,
            model=body.model or default_model, capabilities=tuple(caps),
            max_depth=body.max_depth,
        )
        coord = rt.open_root(_safe_sid(body.session_id))
        try:
            chunks: list[str] = []
            for ev in coord.prompt(body.task):  # coordinator 跑（可调 spawn_agent 等）
                if ev.type == "text_delta":
                    chunks.append(ev.text)
            rt.join(timeout=300)                # 等所有 spawned 子 agent 跑完
            if coord.inbox.pending():           # 子报告已回 → 让 coordinator 汇总
                for ev in coord.prompt("请汇总各子 agent 的完成报告，给出最终结论。"):
                    if ev.type == "text_delta":
                        chunks.append(ev.text)
            snap = rt.snapshot()
            return {
                "session_id": body.session_id, "report": "".join(chunks).strip(),
                "agents": snap["agents"], "plans": snap["plans"],
            }
        finally:
            rt.close()

    @app.post("/agui")
    async def agui(body: dict, request: Request) -> Any:
        """AG-UI 协议端点（SSE）：CopilotKit/AG-UI 前端经 `HttpAgent({url})` 连此。

        收 `RunAgentInput`（thread_id=会话 id、messages=对话），取最后一条 user 消息驱引擎
        （`aprompt()` 异步桥），把 SessionEvent 映成 AG-UI 事件编码成 SSE 流回。新增并行端点、不动
        现有 `/sessions/{sid}/chat` WS。状态/资源面板(STATE_SNAPSHOT)与 HITL 为 phase 2。
        """
        import json

        from ag_ui.core import (
            CustomEvent,
            ReasoningMessageChunkEvent,
            RunAgentInput,
            RunErrorEvent,
            RunFinishedEvent,
            RunStartedEvent,
            TextMessageChunkEvent,
            ToolCallArgsEvent,
            ToolCallEndEvent,
            ToolCallResultEvent,
            ToolCallStartEvent,
        )
        from ag_ui.encoder import EventEncoder
        from fastapi.responses import StreamingResponse

        inp = RunAgentInput.model_validate(body)
        sid = _safe_sid(inp.thread_id)
        text = next((m.content for m in reversed(inp.messages or [])
                     if getattr(m, "role", "") == "user" and getattr(m, "content", None)), "")
        fp = inp.forwarded_props or {}
        enc = EventEncoder(accept=request.headers.get("accept"))  # SSE 或 proto，随客户端

        async def gen():
            yield enc.encode(RunStartedEvent(thread_id=inp.thread_id, run_id=inp.run_id))
            try:
                holder = await asyncio.to_thread(
                    mgr.open, sid, model=fp.get("model"),
                    capabilities=fp.get("capabilities"), corpus=fp.get("corpus"),
                )
                mid = f"{inp.run_id}-m"
                # 引擎 tool_call_id → agui id 映射：多工具时 tool_end 的 args 才不会错挂
                id_map: dict[str, str] = {}
                # 已流式发过 args 的 tool_call_id → tool_end 不再补发（防重复累加坏 JSON）
                streamed: set[str] = set()
                n = 0
                last = ""
                async for ev in holder.engine.aprompt(text):
                    if ev.type == "text_delta":
                        yield enc.encode(TextMessageChunkEvent(
                            message_id=mid, role="assistant", delta=ev.text))
                    elif ev.type == "reasoning_delta":   # 思考单独一路（前端可折叠展示）
                        yield enc.encode(ReasoningMessageChunkEvent(
                            message_id=f"{mid}-think", delta=ev.text))
                    elif ev.type == "tool_start":
                        n += 1
                        aid = f"{inp.run_id}-tc{n}"
                        if ev.tool_call_id:
                            id_map[ev.tool_call_id] = aid
                        last = aid
                        yield enc.encode(ToolCallStartEvent(
                            tool_call_id=aid, tool_call_name=ev.tool_name or "tool"))
                    elif ev.type == "tool_args":   # 流式 args 增量 → 前端实时显示工具目标
                        aid = id_map.get(ev.tool_call_id) or last or f"{inp.run_id}-tc0"
                        streamed.add(ev.tool_call_id)
                        yield enc.encode(ToolCallArgsEvent(tool_call_id=aid, delta=ev.text))
                    elif ev.type == "tool_end":
                        aid = id_map.get(ev.tool_call_id) or last or f"{inp.run_id}-tc0"
                        args = (ev.data or {}).get("args")
                        if args and ev.tool_call_id not in streamed:  # 没流过才补发（防重复累加）
                            yield enc.encode(ToolCallArgsEvent(
                                tool_call_id=aid, delta=json.dumps(args, ensure_ascii=False)))
                        yield enc.encode(ToolCallEndEvent(tool_call_id=aid))
                        if ev.text:   # 工具结果 → 前端渲染器 result（render_chart 据此取图路径）
                            yield enc.encode(ToolCallResultEvent(
                                message_id=f"{aid}-r", tool_call_id=aid,
                                content=ev.text, role="tool"))
                    elif ev.type == "usage":   # 回合用量/成本 → CustomEvent（前端状态栏）
                        yield enc.encode(CustomEvent(name="usage", value=ev.data))
                    elif ev.type == "approval_request":   # HITL：请前端裁决 → CustomEvent
                        yield enc.encode(CustomEvent(name="approval_request", value=ev.data))
                    elif ev.type == "cancelled":   # 用户停止 → 干净收尾（不是 error）
                        break
                    elif ev.type == "error":
                        yield enc.encode(RunErrorEvent(message=ev.text or "error"))
                        return
                yield enc.encode(RunFinishedEvent(thread_id=inp.thread_id, run_id=inp.run_id))
            except Exception as e:  # noqa: BLE001 —— 转 RUN_ERROR，不崩流
                yield enc.encode(RunErrorEvent(message=f"{type(e).__name__}: {e}"))

        return StreamingResponse(gen(), media_type=enc.get_content_type())

    @app.websocket("/swarm/stream")
    async def swarm_stream(ws: WebSocket) -> None:
        """流式版 swarm（C2 WS）：首帧收 RunSwarm，coordinator 经引擎 `aprompt()` **实时**回事件，
        子 agent 跑完后让 coordinator 汇总，末帧回 swarm_done（成员/plan）。经 aprompt 桥，不在事件
        循环里直驱同步引擎。"""
        await ws.accept()
        try:
            body = RunSwarm(**await ws.receive_json())
            if not _SID_RE.match(body.session_id):
                await ws.send_json({"type": "error", "text": "invalid session id"})
                return
            from agentic_studio.infra.swarm import SwarmRuntime

            caps = body.capabilities or resolve_units(skills_root)[0]
            rt = SwarmRuntime(
                base_dir=base_dir, skills_root=skills_root,
                model=body.model or default_model, capabilities=tuple(caps),
                max_depth=body.max_depth,
            )
            coord = rt.open_root(body.session_id)
            try:
                async for ev in coord.aprompt(body.task):       # coordinator 实时事件
                    await ws.send_json(_event_json(ev))
                await asyncio.to_thread(rt.join, 300)            # 等子 agent（阻塞 → 线程池）
                if coord.inbox.pending():
                    async for ev in coord.aprompt("请汇总各子 agent 的完成报告，给出最终结论。"):
                        await ws.send_json(_event_json(ev))
                snap = rt.snapshot()
                await ws.send_json({"type": "swarm_done",
                                    "data": {"agents": snap["agents"], "plans": snap["plans"]}})
            finally:
                rt.close()
        except WebSocketDisconnect:
            pass
        except Exception as e:  # noqa: BLE001 —— 转 error 帧，不崩 WS
            try:
                await ws.send_json({"type": "error", "text": f"{type(e).__name__}: {e}"})
            except Exception:  # noqa: BLE001
                pass

    @app.websocket("/sessions/{sid}/chat")
    async def chat(ws: WebSocket, sid: str) -> None:
        """一连接多回合。出站走 `out` 队列由 pump 发；入站 recv 循环**不阻塞**，故工具人审的
        decision 能在某回合运行中途到达（worker 线程阻塞等它），见 _run_turn。"""
        await ws.accept()
        loop = asyncio.get_running_loop()
        out: asyncio.Queue = asyncio.Queue()       # 出站事件
        pending: dict[str, dict] = {}              # 待人审：id -> {event, approve}
        close = object()
        turn: asyncio.Task | None = None

        async def pump() -> None:
            while True:
                ev = await out.get()
                if ev is close:
                    return
                await ws.send_json(_event_json(ev))

        pump_task = asyncio.create_task(pump())
        try:
            while True:
                msg = await ws.receive_json()
                mtype = msg.get("type")
                if mtype == "close":
                    break
                if mtype == "permission_decision":
                    entry = pending.pop(msg.get("id", ""), None)
                    if entry is not None:
                        entry["approve"] = bool(msg.get("approve"))
                        entry["event"].set()
                    continue
                if not msg.get("text"):
                    await out.put(SessionEvent(type="error", text="empty message"))
                    continue
                if turn is not None and not turn.done():
                    await out.put(SessionEvent(type="error", text="上一回合未结束"))
                    continue
                turn = asyncio.create_task(_run_turn(loop, out, pending, mgr, sid, msg))
        except WebSocketDisconnect:
            pass
        finally:
            for entry in pending.values():  # 放掉仍在等审批的工作线程（默认拒绝）
                entry["approve"] = False
                entry["event"].set()
            out.put_nowait(close)
            try:
                await pump_task
            except Exception:  # noqa: BLE001
                pass

    return app


def _event_json(ev: SessionEvent) -> dict:
    return {
        "type": ev.type, "text": ev.text,
        "tool_name": ev.tool_name, "is_error": ev.is_error, "data": ev.data,
    }


async def _run_turn(
    loop: asyncio.AbstractEventLoop, out: asyncio.Queue, pending: dict,
    mgr: SessionManager, sid: str, payload: dict,
) -> None:
    """工作线程跑一回合；事件入 out。gated_tools 非空时，工具执行前经 approver 桥到 UI 阻塞等审。"""
    done = asyncio.Event()
    counter = {"n": 0}

    def approver(tool_name: str, args: dict) -> bool:
        counter["n"] += 1
        pid = f"{sid}-{counter['n']}"
        ev = threading.Event()
        entry = {"event": ev, "approve": False}
        pending[pid] = entry
        loop.call_soon_threadsafe(
            out.put_nowait,
            SessionEvent(
                type="permission_request", tool_name=tool_name,
                data={"id": pid, "tool_name": tool_name, "args": args},
            ),
        )
        if not ev.wait(timeout=300):  # 5 分钟无回应 → 默认拒绝
            pending.pop(pid, None)
            return False
        return bool(entry["approve"])

    def worker() -> None:
        gate = None
        try:
            holder = mgr.open(
                sid, model=payload.get("model"),
                capabilities=payload.get("capabilities"), corpus=payload.get("corpus"),
            )
            gate = getattr(holder.engine, "approval_gate", None)
            if gate is not None:
                gate.gated_tools = set(payload.get("gated_tools") or [])
                gate.set_approver(approver)
            with holder.lock:
                for ev in holder.engine.prompt(payload["text"]):
                    loop.call_soon_threadsafe(out.put_nowait, ev)
        except Exception as e:  # noqa: BLE001 —— 转成 error 事件，不吞、不崩 WS
            loop.call_soon_threadsafe(
                out.put_nowait, SessionEvent(type="error", text=f"{type(e).__name__}: {e}")
            )
        finally:
            if gate is not None:
                gate.set_approver(None)
            loop.call_soon_threadsafe(done.set)

    threading.Thread(target=worker, daemon=True).start()
    await done.wait()
