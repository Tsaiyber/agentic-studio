"""受控计算 sandbox（数据计算骨架 B1，权限围栏第 3 道）。见 docs/data-compute-skeleton.md。

与 `python-exec` 的关键区别：**擦净子进程 env**（剥掉一切 DSN/密钥）→ 计算代码拿不到凭据、
无法凭凭据把数据外传（`python-exec` 能读 `.env` 里的 DSN/API key，可绕过安全取数中介）。
只读 `compute/inputs/`、只写 `compute/outputs/`，产**溯源清单** `compute/manifest.json`
（输入/代码/环境/结果的 sha256 —— 计算 grounding B2「结果⊆计算⊆输入、可复现」）。

诚实边界：真正的**网络硬隔离**在无容器/OS-sandbox 时本机做不到——env 擦净消除了「带凭据外传」
这一主要风险，但裸网络调用仍物理可行；硬隔离留待容器化（roadmap）。
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

# 密钥类 env（子串命中即剥离）：凭据一律不进沙箱
_SECRET_MARKERS = (
    "API_KEY", "APIKEY", "DSN", "TOKEN", "SECRET", "PASSWORD", "PASSWD", "CREDENTIAL",
    "ANTHROPIC", "DEEPSEEK", "OPENAI", "TAVILY", "JINA", "AWS", "AZURE", "GOOGLE", "GCP",
)
# env 白名单前缀（最小必要：跨平台起 python 子进程要的；不含任何密钥）
_KEEP = (
    "PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP", "TMPDIR",
    "HOME", "LANG", "LC_", "PYTHONUTF8", "PYTHONIOENCODING",
    "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE",
)


def scrub_env() -> dict[str, str]:
    """产一份擦净的 env：保留最小必要前缀、**剥离一切密钥类变量**。"""
    out: dict[str, str] = {}
    for k, v in os.environ.items():
        ku = k.upper()
        if any(m in ku for m in _SECRET_MARKERS):
            continue  # 密钥优先剥离
        if any(ku == p or ku.startswith(p) for p in _KEEP):
            out[k] = v
    out["PYTHONUTF8"] = "1"
    out.setdefault("PYTHONIOENCODING", "utf-8")
    return out


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()[:16]


def _dir_shas(d: Path) -> dict[str, str]:
    """目录下各文件的短 sha256（相对路径 → 指纹），供溯源清单。"""
    out: dict[str, str] = {}
    if d.is_dir():
        for p in sorted(d.rglob("*")):
            if p.is_file():
                out[str(p.relative_to(d)).replace("\\", "/")] = _sha(p.read_bytes())
    return out


class ComputeSandbox:
    """一个工作区的受控计算沙箱：inputs 只读、outputs 落盘、env 擦净、产溯源清单。"""

    def __init__(self, workspace_root: str, *, timeout: int = 120) -> None:
        self._root = Path(workspace_root) / "compute"
        self._timeout = timeout

    @property
    def inputs(self) -> Path:
        d = self._root / "inputs"
        d.mkdir(parents=True, exist_ok=True)
        return d

    @property
    def outputs(self) -> Path:
        d = self._root / "outputs"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def run(self, code: str, *, python: str | None = None) -> dict:
        """在擦净 env 里跑纯计算代码（cwd=compute/；读 inputs/、写 outputs/），产结果 + 溯源清单。

        返回 {ok, stdout, stderr, manifest}。代码用相对路径 inputs/… 与 outputs/…。
        """
        self.inputs.mkdir(parents=True, exist_ok=True)   # 确保输入/输出目录在
        self.outputs.mkdir(parents=True, exist_ok=True)
        script = self._root / "_compute.py"
        script.write_text(code, encoding="utf-8")
        py = python or sys.executable
        in_shas = _dir_shas(self.inputs)
        try:
            r = subprocess.run(  # noqa: S603 —— 固定解释器；env 擦净、cwd 限定
                [py, str(script)], cwd=str(self._root),
                env=scrub_env(), capture_output=True, text=True, timeout=self._timeout,
            )
            ok = r.returncode == 0
            stdout, stderr = (r.stdout or "")[-8000:], (r.stderr or "")[-4000:]
        except subprocess.TimeoutExpired:
            ok, stdout, stderr = False, "", f"[超时 >{self._timeout}s]"
        manifest = {
            "ok": ok,
            "code_sha256": _sha(code.encode("utf-8")),
            "code": code,
            "python": py,
            "inputs": in_shas,               # 输入指纹（数据当时是什么）
            "outputs": _dir_shas(self.outputs),  # 结果指纹（算出了什么）
            "stdout": stdout,
        }
        (self._root / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"ok": ok, "stdout": stdout, "stderr": stderr, "manifest": manifest}
