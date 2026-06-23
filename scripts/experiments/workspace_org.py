"""实测：一个 workspace 同时组织 **DB + 文件夹 + shapefile**，并读 .shp 几何。

热加载 cropland 数据库（DSN 从 config.yaml 派生，**绝不打印密码**）+ 长江文化遗产文件夹（含 .shp），
经 VFS 看组织、经 pyogrio+shapely 读 .shp 几何。无 LLM（只构造引擎）。需 DB 在跑 + geo extra。
"""

import glob
import os
import shutil
import tempfile

import yaml
from dotenv import load_dotenv

load_dotenv()
os.environ.setdefault("OPENAI_API_KEY", "sk-test")
os.environ.setdefault("DEEPSEEK_API_KEY", "sk-test")

from agentic_studio.core.unit import SessionSpec  # noqa: E402
from agentic_studio.infra import geo  # noqa: E402
from agentic_studio.infra.sources import drain_pending  # noqa: E402
from agentic_studio.session.build import build, reconfigure_session  # noqa: E402

CFG = r"E:\WorkSpace\SmartCroplandAnalytics\backend\config.yaml"
FOLDER = r"E:\WorkSpace\heritage\长江文化遗产"


def _dsn() -> str:
    db = yaml.safe_load(open(CFG, encoding="utf-8"))["database"]["main"]
    return f"postgresql://{db['user']}:{db['password']}@{db['host']}:{db['port']}/{db['name']}"


def _paths(backend, mount):
    ls = backend.ls(mount)
    entries = getattr(ls, "entries", ls) or []
    return [e["path"] if isinstance(e, dict) else getattr(e, "path", str(e)) for e in entries]


root = tempfile.mkdtemp(prefix="wsorg-")
skills = os.path.join(root, "skills")
os.makedirs(skills, exist_ok=True)
spec = SessionSpec(session_id="org", workspace_root=os.path.join(root, "ws"))
sess = None
try:
    sess = build(spec, skills_root=skills)
    print("[1] 建会话 OK（初始空）")

    # 一次热加载：DB（DSN 不打印）+ 文件夹
    delta = drain_pending([
        {"op": "mount", "source": _dsn(), "name": "crop"},
        {"op": "mount", "source": FOLDER, "name": "cjwh"},
    ], workspace_root=spec.workspace_root)
    print(f"[2] delta：add_db={[a for a, _ in delta['add_db']]} "
          f"add_mounts={list(delta['add_mounts'])}")
    spec, sess = reconfigure_session(sess, spec, skills_root=skills, **delta)
    print(f"[3] reconfigure OK（续跑）  mounts={list(spec.mounts)}  "
          f"db={[a for a, _ in spec.db_specs]}")

    print("\n=== workspace 组织（各挂载点 VFS ls）===")
    for mp in ("/", "/loaded/cjwh", "/db/crop"):
        try:
            print(f"  {mp} → {_paths(sess._backend, mp)[:8]}")
        except Exception as e:  # noqa: BLE001
            print(f"  {mp} → [读失败：{type(e).__name__}: {e}]")

    print("\n=== 读 .shp 几何（pyogrio + shapely）===")
    shps = [s for s in glob.glob(os.path.join(FOLDER, "**", "*.shp"), recursive=True)
            if os.sep + ".venv" + os.sep not in s]
    shps.sort(key=os.path.getsize)
    print(f"  文件夹下 .shp 共 {len(shps)} 个")
    read_ok = False
    for shp in shps:
        try:
            info = geo.read_info(shp)
            out = geo.read_shapefile(shp, max_features=2)
        except Exception as e:  # noqa: BLE001 —— 跳过缺伴随文件/损坏的
            print(f"  跳过 {os.path.relpath(shp, FOLDER)[:40]}：{type(e).__name__}")
            continue
        print(f"  读 {os.path.relpath(shp, FOLDER)}")
        print(f"    几何={info['geometry_type']} 要素={info['features']} CRS={info['crs']}")
        print(f"    字段={info['fields'][:6]}")
        for feat in out["features"]:
            g = feat["geometry"]
            props = dict(list(feat["properties"].items())[:3])
            print(f"      {g.geom_type} {str(g)[:55]}  属性={props}")
        read_ok = True
        break
    msg = "OK ✅ workspace 组织 DB+文件夹+shapefile，.shp 几何可读" if read_ok else "shp 读取未成功"
    print(f"\n{msg}")
finally:
    if sess is not None:
        try:
            sess.close()
        except Exception:  # noqa: BLE001
            pass
    shutil.rmtree(root, ignore_errors=True)
