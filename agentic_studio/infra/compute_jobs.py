"""异步计算作业（数据计算骨架 B1 的「中等档」）——长任务不阻塞 agent 主循环。

**为什么需要**：`ComputeSandbox.run()` 是同步阻塞 + 短超时。一个跑几十分钟的处理会把 agent 主
循环、整个回合、SSE 流全卡住；而回合级取消只在**工具执行前**检查（点 C），长工具一旦开跑就打
不断；超时直接砍掉，中间成果全丢。

**形态**：`submit()` 立刻返回 job_id，计算在子进程里跑；状态与产物**全部落盘**（架构纪律 4
workspace-as-state）。于是：
- agent 提交后可以先干别的，**跨回合**回来查（工作区即状态，不依赖对话历史）；
- **引擎重启**后作业状态仍可读（`done.json` 哨兵是跨进程的唯一真相，不靠内存里的 Popen）；
- 作业可单独取消（区别于回合取消）；
- 每个作业产自己的溯源清单 `manifest.json`（计算 grounding B2：结果⊆计算⊆输入、可复现）。

**隔离沿用 `ComputeSandbox` 的口径**：擦净 env（无 DSN/密钥）、cwd 限定在作业目录、
只读 `inputs/`、只写 `outputs/`。诚实边界同 compute.py：无容器时做不到网络硬隔离。

**超时是自执行的**：包装脚本自带看门狗线程，到点自杀并写 `done.json`——不依赖有人来轮询，
否则一个没人管的跑飞作业会永远烧 CPU（与 P0 预算闸同一道理：闸必须自己合上）。

磁盘布局（每作业一个目录）：
    compute/jobs/<job_id>/
        code.py        agent 提供的纯计算代码（cwd 即此目录，用相对路径 inputs/ outputs/）
        _wrap.py       生成的包装脚本：跑 code.py，无论成败/超时都写 done.json
        status.json    提交时写：{job_id,name,state,submitted,pid,deadline,code_sha256}
        done.json      子进程写：{state,error,ended}  ← 终态的唯一真相（跨进程可靠）
        stdout.log / stderr.log
        inputs/ outputs/
        manifest.json  终结时由父进程写：溯源指纹（B2）
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any

from agentic_studio.infra.compute import _dir_shas, _sha, scrub_env

# 终态：一旦落到这些状态就不再变（status() 可安全缓存/直接返回）
TERMINAL = ("succeeded", "failed", "cancelled", "timeout", "interrupted")

_STDOUT_TAIL = 8000
_STDERR_TAIL = 4000


def _pid_alive(pid: int) -> bool:
    """进程是否还活着（跨平台）。PID 复用有理论风险，故 `done.json` 才是终态真相。"""
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000  # noqa: N806
        STILL_ACTIVE = 259  # noqa: N806
        k32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = k32.GetExitCodeProcess(h, ctypes.byref(code))
        k32.CloseHandle(h)
        return bool(ok) and code.value == STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, PermissionError, OSError):
        return False
    return True


def _wrapper_source(timeout: float | None) -> str:
    """包装脚本：跑 code.py，**无论成败/异常/超时都写 done.json**。

    看门狗线程让超时自执行（不依赖有人轮询）。脚本不 import 本项目任何东西——
    env 已擦净、无 PYTHONPATH，子进程本就 import 不到，这也正是隔离的意思。
    """
    watchdog = ""
    if timeout:
        watchdog = f"""
def _watchdog():
    _write({{"state": "timeout", "error": "超时 >{timeout}s"}})
    os._exit(9)

_t = threading.Timer({timeout!r}, _watchdog)
_t.daemon = True
_t.start()
"""
    return f'''import json, os, runpy, threading, time, traceback

def _write(res):
    res["ended"] = time.time()
    with open("done.json", "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False)
{watchdog}
try:
    runpy.run_path("code.py", run_name="__main__")
    _res = {{"state": "succeeded", "error": ""}}
except SystemExit as e:
    _res = ({{"state": "succeeded", "error": ""}} if e.code in (0, None)
            else {{"state": "failed", "error": "SystemExit: %s" % (e.code,)}})
except BaseException:
    _res = {{"state": "failed", "error": traceback.format_exc()[-4000:]}}
_write(_res)
'''


class ComputeJobRunner:
    """一个工作区的异步计算作业管理器（提交 / 查状态 / 取结果 / 取消 / 列举）。

    无内存状态依赖：所有查询都从磁盘重建，故**引擎重启后依然可用**。
    """

    def __init__(self, workspace_root: str, *, python: str | None = None) -> None:
        self._root = Path(workspace_root) / "compute" / "jobs"
        self._python = python or sys.executable

    # ── 路径 ──

    def _dir(self, job_id: str) -> Path:
        d = self._root / job_id
        if not d.is_dir():
            raise KeyError(f"无此作业：{job_id}")
        return d

    @staticmethod
    def _read(p: Path) -> dict:
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    @staticmethod
    def _tail(p: Path, n: int) -> str:
        try:
            return p.read_text(encoding="utf-8", errors="replace")[-n:]
        except OSError:
            return ""

    # ── 提交 ──

    def submit(
        self,
        code: str,
        *,
        inputs: dict[str, str] | None = None,
        input_dirs: dict[str, str] | None = None,
        timeout: float | None = None,
        name: str = "",
    ) -> str:
        """落盘代码与输入 → 起子进程 → **立刻返回 job_id**（不等它跑完）。

        `inputs`：{文件名: 文本内容} → `inputs/<文件名>`。
        `input_dirs`：{子目录名: 宿主目录} → 整目录拷进 `inputs/<子目录名>/`
        （计算图用它把上游步骤的产物投放给下游，故下游代码读 `inputs/<上游step>/…`）。
        """
        job_id = uuid.uuid4().hex[:12]
        d = self._root / job_id
        (d / "inputs").mkdir(parents=True, exist_ok=True)
        (d / "outputs").mkdir(parents=True, exist_ok=True)
        for fname, content in (inputs or {}).items():
            (d / "inputs" / fname).write_text(content, encoding="utf-8")
        for sub, src in (input_dirs or {}).items():
            if Path(src).is_dir():
                shutil.copytree(src, d / "inputs" / sub, dirs_exist_ok=True)
        (d / "code.py").write_text(code, encoding="utf-8")
        (d / "_wrap.py").write_text(_wrapper_source(timeout), encoding="utf-8")

        out_f = (d / "stdout.log").open("w", encoding="utf-8")
        err_f = (d / "stderr.log").open("w", encoding="utf-8")
        proc = subprocess.Popen(  # noqa: S603 —— 固定解释器；env 擦净、cwd 限定在作业目录
            [self._python, "_wrap.py"],
            cwd=str(d), env=scrub_env(), stdout=out_f, stderr=err_f, text=True,
        )
        now = time.time()
        (d / "status.json").write_text(json.dumps({
            "job_id": job_id,
            "name": name,
            "state": "running",
            "submitted": now,
            "pid": proc.pid,
            "deadline": (now + timeout) if timeout else None,
            "timeout": timeout,
            "code_sha256": _sha(code.encode("utf-8")),
            "python": self._python,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        return job_id

    # ── 终结（写 manifest = 计算 grounding B2）──

    def _finalize(self, d: Path, st: dict, state: str, error: str = "") -> dict:
        st["state"] = state
        st["ended"] = st.get("ended") or time.time()
        st["error"] = error
        (d / "status.json").write_text(
            json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")
        if not (d / "manifest.json").is_file():
            code = (d / "code.py").read_text(encoding="utf-8", errors="replace")
            manifest = {
                "job_id": st.get("job_id"),
                "state": state,
                "code_sha256": st.get("code_sha256"),
                "code": code,
                "python": st.get("python"),
                "inputs": _dir_shas(d / "inputs"),     # 数据当时是什么
                "outputs": _dir_shas(d / "outputs"),   # 算出了什么
                "stdout": self._tail(d / "stdout.log", _STDOUT_TAIL),
                "elapsed": round((st.get("ended") or 0) - (st.get("submitted") or 0), 3),
            }
            (d / "manifest.json").write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        return st

    # ── 查询 ──

    def status(self, job_id: str) -> dict:
        """当前状态。终态直接返回；running 时按 done.json → deadline → pid 三步判定。"""
        d = self._dir(job_id)
        st = self._read(d / "status.json")
        if st.get("state") in TERMINAL:
            return self._public(d, st)

        done = self._read(d / "done.json")
        if done.get("state"):   # 子进程自己写的终态（跨进程唯一真相）
            st["ended"] = done.get("ended")
            return self._public(d, self._finalize(d, st, done["state"], done.get("error", "")))

        deadline = st.get("deadline")
        if deadline and time.time() > deadline:
            self._kill(st.get("pid", 0))
            return self._public(d, self._finalize(d, st, "timeout", f"超时 >{st.get('timeout')}s"))

        if not _pid_alive(int(st.get("pid") or 0)):
            # 进程没了却没写 done.json —— 被外部杀掉 / 引擎重启带走了子进程。
            # 诚实地报 interrupted，而不是继续骗人说 running。
            return self._public(d, self._finalize(d, st, "interrupted", "进程消失且未写 done.json"))

        st["elapsed"] = round(time.time() - (st.get("submitted") or 0), 3)
        return self._public(d, st)

    def _public(self, d: Path, st: dict) -> dict:
        out = {
            "job_id": st.get("job_id"),
            "name": st.get("name", ""),
            "state": st.get("state"),
            "elapsed": st.get("elapsed")
            or round((st.get("ended") or time.time()) - (st.get("submitted") or 0), 3),
            "error": st.get("error", ""),
        }
        if st.get("state") in TERMINAL:
            out["outputs"] = sorted(p.name for p in (d / "outputs").glob("*") if p.is_file())
        return out

    def wait(self, job_id: str, seconds: float = 10.0, *, poll: float = 0.2) -> dict:
        """有界等待：最多等 `seconds`，到点就返回当前状态（**永不无限阻塞 agent**）。"""
        deadline = time.time() + max(0.0, seconds)
        st = self.status(job_id)
        while st["state"] not in TERMINAL and time.time() < deadline:
            time.sleep(poll)
            st = self.status(job_id)
        return st

    def result(self, job_id: str) -> dict:
        """终态结果：产物清单 + stdout/stderr 尾 + 溯源清单路径。未终结则先返回当前状态。"""
        st = self.status(job_id)
        d = self._dir(job_id)
        if st["state"] not in TERMINAL:
            return st
        return {
            **st,
            "stdout": self._tail(d / "stdout.log", _STDOUT_TAIL),
            "stderr": self._tail(d / "stderr.log", _STDERR_TAIL),
            "manifest_path": str(d / "manifest.json"),
            "outputs_dir": str(d / "outputs"),
        }

    # ── 取消 ──

    def _kill(self, pid: int) -> None:
        if pid > 0 and _pid_alive(pid):
            try:
                if os.name == "nt":
                    subprocess.run(  # noqa: S603,S607 —— 杀进程树（子进程可能再起子进程）
                        ["taskkill", "/F", "/T", "/PID", str(pid)],
                        capture_output=True, check=False, timeout=10,
                    )
                else:
                    os.kill(pid, 9)
            except (OSError, subprocess.SubprocessError):
                pass

    def cancel(self, job_id: str) -> dict:
        """取消一个作业（区别于回合取消）。已终结则原样返回。"""
        d = self._dir(job_id)
        st = self._read(d / "status.json")
        if st.get("state") in TERMINAL:
            return self._public(d, st)
        self._kill(int(st.get("pid") or 0))
        # 竞态：子进程可能在被杀前刚写完 done.json —— 它的终态优先，我们不覆盖。
        done = self._read(d / "done.json")
        if done.get("state"):
            return self._public(d, self._finalize(d, st, done["state"], done.get("error", "")))
        (d / "done.json").write_text(
            json.dumps({"state": "cancelled", "error": "用户取消", "ended": time.time()},
                       ensure_ascii=False), encoding="utf-8")
        return self._public(d, self._finalize(d, st, "cancelled", "用户取消"))

    # ── 列举 ──

    def list(self) -> list[dict[str, Any]]:
        """本工作区所有作业的当前状态（按提交时间倒序）。"""
        if not self._root.is_dir():
            return []
        rows = []
        for d in self._root.iterdir():
            if (d / "status.json").is_file():
                try:
                    rows.append(self.status(d.name))
                except KeyError:
                    continue
        def _submitted(jid: str) -> float:
            return self._read(self._root / jid / "status.json").get("submitted", 0)

        return sorted(rows, key=lambda j: _submitted(j["job_id"]), reverse=True)
