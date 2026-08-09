"""异步计算作业（infra/compute_jobs.py）—— 确定性单测，无 LLM。

锁住的性质：提交不阻塞、状态落盘（跨进程可重建）、超时自执行、可取消、
终态写溯源清单（B2）、密钥 env 不可见、进程消失时诚实报 interrupted。
"""

import json
import time
from pathlib import Path

import pytest

from agentic_studio.infra.compute_jobs import TERMINAL, ComputeJobRunner


def _runner(tmp_path) -> ComputeJobRunner:  # noqa: ANN001
    return ComputeJobRunner(str(tmp_path))


def _wait(r: ComputeJobRunner, jid: str, seconds: float = 30.0) -> dict:
    st = r.wait(jid, seconds)
    assert st["state"] in TERMINAL, f"作业未终结：{st}"
    return st


# ── 基本：跑通、产物、溯源 ──


def test_submit_returns_immediately_and_job_succeeds(tmp_path):
    r = _runner(tmp_path)
    t0 = time.time()
    jid = r.submit(
        "import time; time.sleep(0.6)\n"
        "open('outputs/answer.txt','w',encoding='utf-8').write('42')\n"
        "print('done')\n",
        name="慢一点",
    )
    # 提交必须立刻返回：不能把 agent 主循环卡在这
    assert time.time() - t0 < 0.5
    assert r.status(jid)["state"] == "running"

    st = _wait(r, jid)
    assert st["state"] == "succeeded"
    assert st["outputs"] == ["answer.txt"]

    res = r.result(jid)
    assert "done" in res["stdout"]
    man = json.loads(Path(res["manifest_path"]).read_text(encoding="utf-8"))
    # 计算 grounding：输入/代码/结果指纹俱全，可复核「这个数怎么来的」
    assert man["state"] == "succeeded"
    assert man["code_sha256"] and man["code"]
    assert "answer.txt" in man["outputs"]


def test_inputs_are_staged_and_fingerprinted(tmp_path):
    r = _runner(tmp_path)
    jid = r.submit(
        "v = open('inputs/x.txt',encoding='utf-8').read().strip()\n"
        "open('outputs/y.txt','w',encoding='utf-8').write(str(int(v)*2))\n",
        inputs={"x.txt": "21"},
    )
    _wait(r, jid)
    res = r.result(jid)
    man = json.loads(Path(res["manifest_path"]).read_text(encoding="utf-8"))
    assert "x.txt" in man["inputs"]        # 数据当时是什么
    assert "y.txt" in man["outputs"]       # 算出了什么
    assert (Path(res["outputs_dir"]) / "y.txt").read_text(encoding="utf-8") == "42"


def test_failure_is_captured_not_raised(tmp_path):
    r = _runner(tmp_path)
    jid = r.submit("raise ValueError('boom')\n")
    st = _wait(r, jid)
    assert st["state"] == "failed"
    assert "boom" in st["error"] or "boom" in r.result(jid)["stderr"]


# ── 隔离：密钥不进沙箱（权限围栏第 3 道）──


def test_secrets_not_visible_to_job(tmp_path, monkeypatch):
    monkeypatch.setenv("MY_DB_DSN", "postgres://u:p@h/db")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-not-leak")
    r = _runner(tmp_path)
    jid = r.submit(
        "import os, json\n"
        "open('outputs/env.json','w',encoding='utf-8').write(json.dumps(sorted(os.environ)))\n"
    )
    _wait(r, jid)
    env_keys = json.loads(
        (Path(r.result(jid)["outputs_dir"]) / "env.json").read_text(encoding="utf-8")
    )
    upper = [k.upper() for k in env_keys]
    assert not any("DSN" in k for k in upper)
    assert not any("API_KEY" in k or "ANTHROPIC" in k for k in upper)


# ── 超时自执行（不依赖有人来轮询）──


def test_timeout_is_self_enforcing(tmp_path):
    r = _runner(tmp_path)
    jid = r.submit("import time; time.sleep(30)\n", timeout=0.6)
    # 故意不轮询，等它自己看门狗自杀
    time.sleep(2.0)
    done = json.loads((tmp_path / "compute" / "jobs" / jid / "done.json").read_text("utf-8"))
    assert done["state"] == "timeout"      # 子进程自己写的，不是父进程事后补的
    assert r.status(jid)["state"] == "timeout"


# ── 取消（区别于回合取消）──


def test_cancel_kills_running_job(tmp_path):
    r = _runner(tmp_path)
    jid = r.submit("import time; time.sleep(30)\n")
    assert r.status(jid)["state"] == "running"
    st = r.cancel(jid)
    assert st["state"] == "cancelled"
    assert r.status(jid)["state"] == "cancelled"   # 终态稳定


def test_cancel_of_finished_job_is_noop(tmp_path):
    r = _runner(tmp_path)
    jid = r.submit("print('x')\n")
    _wait(r, jid)
    assert r.cancel(jid)["state"] == "succeeded"   # 不把已成功的改成 cancelled


# ── 跨进程：状态全从磁盘重建（引擎重启后仍可查）──


def test_status_rebuilt_from_disk_by_fresh_runner(tmp_path):
    r1 = _runner(tmp_path)
    jid = r1.submit("open('outputs/a.txt','w',encoding='utf-8').write('ok')\n")
    _wait(r1, jid)
    r2 = _runner(tmp_path)                 # 全新实例＝模拟引擎重启，无任何内存状态
    assert r2.status(jid)["state"] == "succeeded"
    assert r2.result(jid)["outputs"] == ["a.txt"]


def test_orphaned_job_reports_interrupted_not_running(tmp_path):
    """进程没了却没写 done.json（被外部杀 / 引擎重启带走子进程）→ 诚实报 interrupted。"""
    r = _runner(tmp_path)
    jid = r.submit("import time; time.sleep(30)\n")
    d = tmp_path / "compute" / "jobs" / jid
    r._kill(json.loads((d / "status.json").read_text("utf-8"))["pid"])   # 杀掉但不写 done.json
    time.sleep(0.3)
    st = r.status(jid)
    assert st["state"] == "interrupted"
    assert "done.json" in st["error"]


def test_unknown_job_raises(tmp_path):
    with pytest.raises(KeyError):
        _runner(tmp_path).status("nosuchjob")


# ── 列举 ──


def test_list_returns_all_jobs_newest_first(tmp_path):
    r = _runner(tmp_path)
    a = r.submit("print(1)\n", name="a")
    time.sleep(0.05)
    b = r.submit("print(2)\n", name="b")
    _wait(r, a)
    _wait(r, b)
    ids = [j["job_id"] for j in r.list()]
    assert ids[:2] == [b, a]     # 倒序
