"""受控计算 sandbox（infra/compute.py，数据计算骨架 B1）—— env 擦净 + 计算 + 溯源清单。"""

from agentic_studio.infra.compute import ComputeSandbox, scrub_env


def test_scrub_env_strips_secrets_keeps_minimal(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sekret")
    monkeypatch.setenv("CROPLAND_DSN", "postgres://u:p@h/db")
    monkeypatch.setenv("MY_TOKEN", "t")
    monkeypatch.setenv("SOME_SECRET", "s")
    env = scrub_env()
    for leaked in ("ANTHROPIC_API_KEY", "CROPLAND_DSN", "MY_TOKEN", "SOME_SECRET"):
        assert leaked not in env               # 密钥类一律剥离
    assert "PATH" in env                       # 最小必要保留
    assert env.get("PYTHONUTF8") == "1"


def test_run_computes_and_records_manifest(tmp_path):
    sb = ComputeSandbox(str(tmp_path))
    (sb.inputs / "level.txt").write_text("21", encoding="utf-8")
    code = (
        "v = int(open('inputs/level.txt').read())\n"
        "open('outputs/capacity.txt', 'w').write(str(v * 2))\n"
        "print('capacity', v * 2)\n"
    )
    r = sb.run(code)
    assert r["ok"] and "capacity 42" in r["stdout"]
    assert (tmp_path / "compute" / "outputs" / "capacity.txt").read_text(encoding="utf-8") == "42"
    m = r["manifest"]
    # 计算 grounding：输入/代码/结果都留指纹（可复核这个数怎么来的）
    assert "level.txt" in m["inputs"]        # inputs 目录内文件指纹
    assert "capacity.txt" in m["outputs"]    # outputs 目录内文件指纹
    assert m["code_sha256"] and m["code"] == code and m["ok"] is True
    assert (tmp_path / "compute" / "manifest.json").is_file()


def test_subprocess_cannot_read_secret(tmp_path, monkeypatch):
    """关键安全性质：沙箱子进程读不到密钥 env（防计算代码带凭据外传）。"""
    monkeypatch.setenv("SUPER_SECRET_TOKEN", "leak-me")
    sb = ComputeSandbox(str(tmp_path))
    code = ("import os\n"
            "open('outputs/probe.txt','w').write(os.environ.get('SUPER_SECRET_TOKEN','NONE'))\n")
    sb.run(code)
    assert (tmp_path / "compute" / "outputs" / "probe.txt").read_text(encoding="utf-8") == "NONE"


def test_run_failure_reported(tmp_path):
    sb = ComputeSandbox(str(tmp_path))
    r = sb.run("raise ValueError('boom')\n")
    assert r["ok"] is False and "boom" in r["stderr"]
    assert r["manifest"]["ok"] is False
