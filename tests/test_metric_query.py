"""PR-1：runtime 钩子 + metric-query 能力注册。"""

from pathlib import Path

from agentic_studio.infra.session_registry import write_session_meta
from agentic_studio.workflows.chat_runtime import CAPABILITY_TOOLSETS, make_metric_query_tools


def test_metric_query_registered():
    assert "metric-query" in CAPABILITY_TOOLSETS
    assert CAPABILITY_TOOLSETS["metric-query"] is make_metric_query_tools


def test_write_session_meta_preserves_title_on_resume(tmp_path: Path):
    ws = str(tmp_path / "ws")
    write_session_meta(ws, "s1", title="我的会话")
    write_session_meta(ws, "s1", title="")
    meta = (tmp_path / "ws" / ".session.json").read_text(encoding="utf-8")
    assert "我的会话" in meta
