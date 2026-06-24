"""实验 B2（声明式=可复现）：确定性 table renderer 同输入跑 N 次 → 字节一致(0方差)。
对照：LLM 生成的数字会漂移（见实验②/多种子 ablate 的跑间方差）。
纯 DB 读 + 格式化，无 LLM。DSN 派生·打码·口令不打印。

跑法：PYTHONUTF8=1 .venv/Scripts/python.exe scripts/experiments/repro_b2_test.py
"""

from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import yaml  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

from agentic_studio.infra.data.providers import build_provider_set  # noqa: E402

PLUGIN = "agentic_studio/skills/cropland-spatiotemporal"
_CFG = r"E:\WorkSpace\SmartCroplandAnalytics\backend\config.yaml"
N = 8
SPECS = [
    ("series_table", {"code": "FARMLAND_AREA", "region": "四川省", "caption": "耕地面积历年"}),
    ("by_region_table", {"code": "FARMLAND_AREA", "parent": "四川省"}),
]


def _set_dsn() -> None:
    db = yaml.safe_load(open(_CFG, encoding="utf-8"))["database"]["main"]
    os.environ["CROPLAND_DSN"] = (
        f"postgresql://{db['user']}:{db['password']}@{db['host']}:{db['port']}/{db['name']}"
    )


def main() -> None:
    load_dotenv(".env")
    _set_dsn()
    ps = build_provider_set(PLUGIN)
    ws = Path(".cache/b2")
    print(f"=== 实验 B2 声明式可复现（确定性 table renderer × N={N}）===")
    all_ok = True
    for kind, spec in SPECS:
        outs: list[str | None] = []
        for _ in range(N):
            r = ps.renderers[kind].render(spec, ws=ws, sid="t", idx=0)
            outs.append(r[0] if r else None)
        digests = {hashlib.sha256((o or "").encode("utf-8")).hexdigest()[:12] for o in outs}
        uniq = len(digests)
        ok = uniq == 1 and outs[0] is not None
        all_ok = all_ok and ok
        flag = "✅ 0方差（N 次字节一致）" if ok else "⚠ 有漂移/空"
        print(f"\n[{kind}] N={N}  唯一摘要数={uniq}  {flag}")
        if outs[0]:
            print("  样例（含真实数字、确定性）：")
            for ln in outs[0].splitlines()[:6]:
                print("   ", ln)
    ps.close()
    print(f"\n判读：{'声明式数据路径 N 次字节一致 → 可复现得证（对照 LLM 数字跑间漂移）' if all_ok else '存在漂移，需查'}")


if __name__ == "__main__":
    main()
