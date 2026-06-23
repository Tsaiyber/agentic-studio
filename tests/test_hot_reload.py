"""热加载端到端：build → reconfigure_session 挂一个本地文件夹 → 同会话续跑（无 LLM）。

确认动态资源全链通：spec.mounts 模型 + reconfigure 重建 + SqliteSaver 续线程。
"""

import pytest

pytest.importorskip("deepagents")
pytest.importorskip("mirage")


def test_reconfigure_hot_loads_folder_and_resumes(tmp_path, monkeypatch):
    # 仅构造模型客户端需凭据（不发请求）；给假 key。
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test")
    from agentic_studio.core.unit import SessionSpec
    from agentic_studio.session.build import build, reconfigure_session

    skills = tmp_path / "skills"
    skills.mkdir()
    data = tmp_path / "data"
    data.mkdir()
    (data / "note.txt").write_text("hello", encoding="utf-8")

    spec = SessionSpec(session_id="hot", workspace_root=str(tmp_path / "ws"))
    sess = build(spec, skills_root=str(skills))          # 初始无额外挂载
    # 热加载一个本地文件夹 → 关旧+重建（同 session_id → 续跑）
    new_spec, sess2 = reconfigure_session(
        sess, spec, skills_root=str(skills), add_mounts={"/loaded/data": str(data)},
    )
    try:
        assert new_spec.mounts == {"/loaded/data": str(data)}   # 资源进了 spec
        assert sess2.session_id == "hot"                        # 同会话续跑
        assert (tmp_path / "ws" / ".thread.sqlite").is_file()   # 线程态持久（续跑通道在）
    finally:
        sess2.close()
