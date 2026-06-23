"""实测：对话中热加载一个**真实公开 git 开源仓库**，并经 VFS 读回（证明 agent 能看到）。

无 LLM（只构造引擎、不发请求）。需要网络 + git 在 PATH。
跑：uv run python scripts/experiments/hotload_remote.py [git_url] [name]
"""

import os
import shutil
import sys
import tempfile

from dotenv import load_dotenv

load_dotenv()
os.environ.setdefault("OPENAI_API_KEY", "sk-test")
os.environ.setdefault("DEEPSEEK_API_KEY", "sk-test")

from agentic_studio.core.unit import SessionSpec  # noqa: E402
from agentic_studio.infra.sources import drain_pending  # noqa: E402
from agentic_studio.session.build import build, reconfigure_session  # noqa: E402

REPO = sys.argv[1] if len(sys.argv) > 1 else "https://github.com/octocat/Hello-World.git"
NAME = sys.argv[2] if len(sys.argv) > 2 else "hello"

root = tempfile.mkdtemp(prefix="hotload-")
skills = os.path.join(root, "skills")
os.makedirs(skills, exist_ok=True)
spec = SessionSpec(session_id="hot", workspace_root=os.path.join(root, "ws"))

try:
    sess = build(spec, skills_root=skills)
    print(f"[1] 建会话 OK  初始 mounts={spec.mounts}")

    # 热加载远程开源仓库（prepare_source 走 git clone --depth 1 → 挂 /loaded/<name>）
    delta = drain_pending(
        [{"op": "mount", "source": REPO, "name": NAME}], workspace_root=spec.workspace_root
    )
    print(f"[2] clone+delta={delta}")
    new_spec, sess2 = reconfigure_session(sess, spec, skills_root=skills, **delta)
    print(f"[3] reconfigure OK  session_id={sess2.session_id}（续跑）  mounts={new_spec.mounts}")

    # 经 VFS 读回 —— 证明热加载的仓库在 agent 的文件视图里可见可读
    backend = sess2._backend
    listing = backend.ls(f"/loaded/{NAME}")
    entries = getattr(listing, "entries", listing) or []

    def _path(e):  # ls 项是 dict {'path':..., 'is_dir':...}（或带 .path 的对象）
        return e["path"] if isinstance(e, dict) else getattr(e, "path", str(e))

    paths = [_path(e) for e in entries]
    print(f"[4] ls /loaded/{NAME} → {paths}")
    target = next((p for p in paths if "readme" in p.lower()), paths[0] if paths else None)
    if target:
        head = backend.read(target)[:200]  # target 已是完整 VFS 路径
        print(f"[5] read {target} →\n{head}")
    sess2.close()
    print("\nOK ✅ 远程 git 开源仓库 → 对话中热加载 → VFS 可读（同会话续跑）")
finally:
    shutil.rmtree(root, ignore_errors=True)
