"""续跑全接线（F1）：build() 路径的会话持久线程态落 .thread.sqlite，重开同 sid 复用同文件。

锁住"持久 checkpointer 已接线"这一保证（消息级 resume 需 LLM，不在此测；此测确认**持久化通道**在）。
"""

import pytest

pytest.importorskip("deepagents")
pytest.importorskip("mirage")

from pathlib import Path  # noqa: E402

from agentic_studio.session.build import build_chat_session  # noqa: E402


def test_build_session_persists_and_reopens_thread_sqlite(tmp_path, monkeypatch):
    # 仅构造模型客户端（不发请求）需凭据；给假 key 满足凭据检查，全程不调 LLM。
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test")
    ws = str(tmp_path / "ws")
    skills = tmp_path / "skills"
    skills.mkdir()
    sqlite = Path(ws) / ".thread.sqlite"

    s = build_chat_session(ws, skills_root=str(skills), capabilities=[], session_id="r1")
    try:
        assert sqlite.is_file()                 # 持久 checkpointer 已建（≠ InMemorySaver）
    finally:
        s.close()

    # 重开同 sid → 同 workspace、同 .thread.sqlite（续跑：线程态从此文件恢复）
    s2 = build_chat_session(ws, skills_root=str(skills), capabilities=[], session_id="r1")
    try:
        assert sqlite.is_file()
    finally:
        s2.close()
