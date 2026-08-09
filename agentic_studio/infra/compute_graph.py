"""计算图执行器（数据计算骨架 B1「复杂档」）——多分支 / 循环 / 检查点。

契约见 `core/compute_plan.py`（纯 Pydantic）。每一步都是一个受控沙箱作业
（`infra/compute_jobs.ComputeJobRunner`），故**长步骤天然异步**、可取消、有溯源清单。

**poll 驱动的确定性推进**：没有常驻后台驱动线程。`advance()` 每调一次就把图往前推一格
（幂等），状态**全部落盘**。于是：
- 引擎重启后，下一次 `advance()` 从检查点自然接上（架构纪律 4：工作区即状态）；
- agent 提交后可以先干别的，跨回合回来推进；
- 并行分支＝一次 `advance()` 里把所有 ready 的步骤同时起作业（各自子进程）。

**检查点与 grounding 共用同一份指纹**：每步记 `code_sha` + `inputs_sha`。重跑时，若某步
上次成功、且代码与投放进来的上游产物指纹都没变，则**跳过并复用其产物**——这正是
`manifest.json` 里已有的 sha256，不另造一套 checkpoint 状态。

**分支与循环的判据是确定性谓词**（读某步 outputs 里的 JSON 字段比阈值），不是 LLM 判断；
否则「同输入+同代码+同环境→同结果」不成立，计算 grounding（B2）随之失效。
"""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any

from agentic_studio.core.compute_plan import ComputePlan, ComputeStep, Predicate
from agentic_studio.infra.compute import _dir_shas, _sha
from agentic_studio.infra.compute_jobs import TERMINAL as JOB_TERMINAL
from agentic_studio.infra.compute_jobs import ComputeJobRunner

# 步骤终态
STEP_TERMINAL = ("succeeded", "failed", "skipped", "blocked", "cancelled")
GRAPH_TERMINAL = ("succeeded", "failed", "cancelled")


class ComputeGraph:
    """一个工作区的计算图管理器：提交 / 推进 / 查状态 / 取消。"""

    def __init__(self, workspace_root: str) -> None:
        self._ws = Path(workspace_root)
        self._root = self._ws / "compute" / "graphs"
        self._jobs = ComputeJobRunner(workspace_root)

    # ── 路径 / IO ──

    def _dir(self, gid: str) -> Path:
        d = self._root / gid
        if not d.is_dir():
            raise KeyError(f"无此计算图：{gid}")
        return d

    @staticmethod
    def _load(p: Path) -> dict:
        return json.loads(p.read_text(encoding="utf-8"))

    @staticmethod
    def _save(p: Path, obj: dict) -> None:
        p.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")

    def _job_outputs(self, job_id: str) -> Path:
        return self._ws / "compute" / "jobs" / job_id / "outputs"

    # ── 提交 ──

    def submit(self, plan: ComputePlan, *, reuse_from: str | None = None) -> str:
        """校验图 → 建状态 → 推一格（起首批 ready 步骤）。返回 graph_id。

        `reuse_from`：从旧图继承**代码指纹未变**的成功步骤（增量重跑，跳过不必重算的）。
        """
        plan.validate_dag()  # 坏图在提交期就拒（早失败，不等跑到一半）
        gid = uuid.uuid4().hex[:12]
        d = self._root / gid
        d.mkdir(parents=True, exist_ok=True)
        self._save(d / "plan.json", plan.model_dump(mode="json"))

        prior: dict[str, dict] = {}
        if reuse_from:
            try:
                prior = self._load(self._dir(reuse_from) / "state.json").get("steps", {})
            except (KeyError, OSError, ValueError):
                prior = {}

        steps: dict[str, dict] = {}
        for s in plan.steps:
            code_sha = _sha(s.code.encode("utf-8"))
            old = prior.get(s.id, {})
            if old.get("state") == "succeeded" and old.get("code_sha") == code_sha:
                # 指纹未变 → 直接继承成果（下面 advance 时若上游产物变了会被推翻，见 _inputs_sha）
                steps[s.id] = {**old, "reused": True}
            else:
                steps[s.id] = {"state": "pending", "job_id": "", "iter": 0,
                               "code_sha": code_sha, "error": ""}
        self._save(d / "state.json", {
            "graph_id": gid, "name": plan.name, "state": "running",
            "submitted": time.time(), "steps": steps,
        })
        self.advance(gid)
        return gid

    # ── 谓词 ──

    def _predicate(self, st: dict, p: Predicate) -> bool:
        """读 `<p.step>` 最近一次作业 outputs 下的 `p.file`（JSON），判定 `p`。

        文件缺失 / 非 JSON / 该步没跑过 → False（fail-closed：判不了就当不成立）。
        """
        entry = st["steps"].get(p.step) or {}
        job_id = entry.get("job_id")
        if not job_id:
            return False
        f = self._job_outputs(job_id) / p.file
        try:
            payload = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        return p.check(payload) if isinstance(payload, dict) else False

    # ── 起一步 ──

    def _seed_dirs(self, st: dict, step: ComputeStep, *, prev_job: str = "") -> dict[str, str]:
        """本步要投放进 `inputs/` 的上游产物目录：每个 need 一个子目录；循环再加 `_prev`。"""
        dirs = {}
        for n in step.needs:
            jid = (st["steps"].get(n) or {}).get("job_id")
            if jid:
                dirs[n] = str(self._job_outputs(jid))
        if prev_job:
            dirs["_prev"] = str(self._job_outputs(prev_job))
        return dirs

    @staticmethod
    def _inputs_sha(seed: dict[str, str]) -> str:
        """投放进来的上游产物的合成指纹（决定「能否跳过重算」）。"""
        acc: dict[str, str] = {}
        for name, src in sorted(seed.items()):
            for rel, sha in sorted(_dir_shas(Path(src)).items()):
                acc[f"{name}/{rel}"] = sha
        return _sha(json.dumps(acc, sort_keys=True).encode("utf-8"))

    def _start(
        self, st: dict, step: ComputeStep, *, iteration: int = 0, prev_job: str = ""
    ) -> None:
        seed = self._seed_dirs(st, step, prev_job=prev_job)
        entry = st["steps"][step.id]
        ish = self._inputs_sha(seed)

        # 增量：上次成功 + 代码指纹同 + 上游产物指纹同 → 跳过重算，复用产物
        reused = entry.pop("reused", False)   # 无论走哪条路都清掉，避免下轮 advance 重复处理
        if reused and entry.get("state") == "succeeded" and entry.get("inputs_sha") == ish:
            entry["skipped_recompute"] = True
            return

        job_id = self._jobs.submit(
            step.code, input_dirs=seed, timeout=step.timeout, name=f"{step.id}#{iteration}"
        )
        entry.update({"state": "running", "job_id": job_id, "iter": iteration,
                      "inputs_sha": ish, "error": ""})

    # ── 推进（幂等；每次调用把图往前推一格）──

    def advance(self, gid: str) -> dict:
        d = self._dir(gid)
        st = self._load(d / "state.json")
        if st["state"] in GRAPH_TERMINAL:
            return self._summary(st)
        plan = ComputePlan.model_validate(self._load(d / "plan.json"))
        by_id = plan.by_id()

        # ① 收割已跑完的步骤（含循环判定）
        for sid, entry in st["steps"].items():
            if entry.get("state") != "running" or not entry.get("job_id"):
                continue
            js = self._jobs.status(entry["job_id"])
            if js["state"] not in JOB_TERMINAL:
                continue
            step = by_id[sid]
            if js["state"] != "succeeded":
                entry.update({"state": "failed", "error": f"{js['state']}: {js.get('error', '')}"})
                continue
            if step.repeat and not self._predicate(st, step.repeat.until):
                if entry["iter"] + 1 < step.repeat.max_iters:
                    self._start(st, step, iteration=entry["iter"] + 1, prev_job=entry["job_id"])
                    continue
                entry["error"] = f"循环达上限 {step.repeat.max_iters} 轮仍未满足 until"
            entry["state"] = "succeeded"
            entry["outputs"] = sorted(p.name for p in self._job_outputs(entry["job_id"]).glob("*")
                                      if p.is_file())

        # ② 起所有 ready 的步骤（并行分支：一次全起）
        for sid, entry in st["steps"].items():
            if entry.get("state") != "pending" and not entry.get("reused"):
                continue
            step = by_id[sid]
            needs = [st["steps"][n] for n in step.needs]
            if any(n.get("state") not in STEP_TERMINAL for n in needs):
                continue  # 上游还没定，等下一轮
            if any(n.get("state") in ("failed", "blocked", "cancelled") for n in needs):
                entry.update({"state": "blocked", "error": "上游失败"})
                continue
            if any(n.get("state") == "skipped" for n in needs):
                entry["state"] = "skipped"   # 分支没走 → 整条下游都不走
                continue
            if step.when is not None and not self._predicate(st, step.when):
                entry["state"] = "skipped"
                continue
            self._start(st, step, iteration=0)

        # ③ 整图状态 + 落盘（这就是检查点）
        states = [e.get("state") for e in st["steps"].values()]
        if all(s in STEP_TERMINAL for s in states):
            bad = any(s in ("failed", "blocked", "cancelled") for s in states)
            st["state"] = "failed" if bad else "succeeded"
            st["ended"] = time.time()
        self._save(d / "state.json", st)
        return self._summary(st)

    def status(self, gid: str) -> dict:
        """查状态即推进（poll 驱动）。"""
        return self.advance(gid)

    def cancel(self, gid: str) -> dict:
        d = self._dir(gid)
        st = self._load(d / "state.json")
        if st["state"] in GRAPH_TERMINAL:
            return self._summary(st)
        for entry in st["steps"].values():
            if entry.get("state") == "running" and entry.get("job_id"):
                self._jobs.cancel(entry["job_id"])
                entry.update({"state": "cancelled", "error": "用户取消"})
            elif entry.get("state") == "pending":
                entry.update({"state": "cancelled", "error": "图被取消"})
        st["state"] = "cancelled"
        st["ended"] = time.time()
        self._save(d / "state.json", st)
        return self._summary(st)

    # ── 摘要 ──

    @staticmethod
    def _summary(st: dict) -> dict[str, Any]:
        steps = st["steps"]
        done = sum(1 for e in steps.values() if e.get("state") in STEP_TERMINAL)
        running = [sid for sid, e in steps.items() if e.get("state") == "running"]
        return {
            "graph_id": st["graph_id"],
            "name": st.get("name", ""),
            "state": st["state"],
            "progress": f"{done}/{len(steps)}",
            "running": sorted(running),
            "steps": {sid: {k: e.get(k) for k in ("state", "iter", "error", "outputs")
                            if e.get(k) not in (None, "", [])}
                      for sid, e in steps.items()},
        }
