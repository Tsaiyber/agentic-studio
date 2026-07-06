"""上下文工程中间件 ToolResultOffload（infra/context_offload.py）—— 确定性单测。"""

from types import SimpleNamespace

import pytest

pytest.importorskip("langchain")
from langchain_core.messages import ToolMessage  # noqa: E402

from agentic_studio.infra.context_offload import OFFLOAD_DIR, ToolResultOffload  # noqa: E402


def _req(name: str, cid: str = "cid12345"):
    # wrap_tool_call 只读 request.tool_call，鸭子类型即可（免构造真 ToolCallRequest）
    return SimpleNamespace(tool_call={"name": name, "id": cid, "args": {}})


def _tm(text: str, name: str = "run_sql", cid: str = "cid12345") -> ToolMessage:
    return ToolMessage(content=text, tool_call_id=cid, name=name, status="success")


def test_small_result_passes_through(tmp_path):
    mw = ToolResultOffload(str(tmp_path), max_chars=100)
    out = mw.wrap_tool_call(_req("run_sql"), lambda r: _tm("short"))
    assert out.content == "short"
    assert not (tmp_path / OFFLOAD_DIR).exists()  # 未触发 → 未落盘


def test_large_result_offloaded_and_recoverable(tmp_path):
    big = "X" * 500
    mw = ToolResultOffload(str(tmp_path), max_chars=100, preview_chars=30)
    out = mw.wrap_tool_call(_req("run_sql", "abcd1234ef"), lambda r: _tm(big, cid="abcd1234ef"))
    # 上下文里只留预览 + read_file 指针
    assert out.content.startswith("X" * 30)
    assert "read_file" in out.content and f"/{OFFLOAD_DIR}/" in out.content
    assert len(out.content) < len(big)
    # tool_use/tool_result 配对字段保留
    assert out.tool_call_id == "abcd1234ef"
    assert out.name == "run_sql" and out.status == "success"
    # 全文落盘、逐字可回取（不丢真值）
    f = tmp_path / OFFLOAD_DIR / "run_sql-abcd1234.md"
    assert f.read_text(encoding="utf-8") == big


def test_exempt_tool_not_offloaded(tmp_path):
    big = "Y" * 500
    mw = ToolResultOffload(str(tmp_path), max_chars=100)
    out = mw.wrap_tool_call(_req("read_file"), lambda r: _tm(big, name="read_file"))
    assert out.content == big  # read_file 是回取通道，免卸载（否则成环）
    assert not (tmp_path / OFFLOAD_DIR).exists()


def test_non_toolmessage_passthrough(tmp_path):
    mw = ToolResultOffload(str(tmp_path), max_chars=1)
    out = mw.wrap_tool_call(_req("x"), lambda r: "raw string")
    assert out == "raw string"  # 非标准 ToolMessage 原样透传
