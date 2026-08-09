"""联网冒烟：拿真 key 跑一个真实回合，逐项断言引擎的关键链路。

与 `tests/`（hermetic、零网络）互补——单测抓不到"provider 真返回了什么、langchain 真透出了
什么"这类接口漂移。典型例子：`reasoning_content` 曾被裸 ChatOpenAI 静默丢弃，13 条假消息单测
全绿、真实链路却是断的。本脚本专治这一类。

用法：
  uv run python scripts/smoke_live.py                          # 默认模型，全项
  uv run python scripts/smoke_live.py -m deepseek:deepseek-v4-pro
  uv run python scripts/smoke_live.py --effort high            # 严格断言思考外露
  uv run python scripts/smoke_live.py --effort off             # 验思考总闸（应无思考分片）
  uv run python scripts/smoke_live.py --no-thinking-check      # 模型不支持思考时跳过该项

思考项按解析出的档位三态判定（实测：low 档 DeepSeek 会**自行跳过**思考，故不作硬断言）：
  off → 断言"必无思考"  ·  high/max → 断言"必有思考"  ·  low → 仅报告，不判定。

退出码：0=全通过；1=有断言失败（每项都会打印实测值，便于定位断在哪一层）。
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from collections import Counter
from pathlib import Path

from dotenv import load_dotenv

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
load_dotenv(REPO / ".env")

from agentic_studio.infra.providers import catalog  # noqa: E402
from agentic_studio.session import build_chat_session  # noqa: E402

PROMPT = (
    "用 write_file 把 42 写进 /answer.txt，"
    "然后用一句话回答：42 的质因数分解是什么？"
)


def _fmt(ok: bool) -> str:
    return "[ OK ]" if ok else "[FAIL]"


def main() -> int:
    ap = argparse.ArgumentParser(description="联网冒烟（真实 API 调用，会产生费用）")
    ap.add_argument("-m", "--model", default="deepseek:deepseek-v4-flash")
    ap.add_argument("--effort", default=None,
                    help="思考深度；off/none 关思考。不传=用目录默认或 AS_EFFORT")
    ap.add_argument("--no-thinking-check", action="store_true",
                    help="跳过「思考外露」断言（模型无思考模式时用）")
    args = ap.parse_args()

    info = catalog.get(args.model)
    auth_env = info.auth_env if info else ""
    if auth_env and not os.environ.get(auth_env):
        print(f"[跳过] {args.model} 需要 {auth_env}，.env 里没有")
        return 0
    if args.effort is not None:
        os.environ["AS_EFFORT"] = args.effort
    # 用引擎自己的解析器定档，别在这里重算一遍口径（否则脚本与实现会悄悄漂移）
    from agentic_studio.infra.llm import _resolve_effort

    eff = _resolve_effort(args.model, None)

    src = "AS_EFFORT" if os.environ.get("AS_EFFORT") else "目录默认"
    print(f"模型 = {args.model}   思考档 = {eff or 'off（关思考）'}（来自{src}）")
    print(f"提示 = {PROMPT}\n")

    ws = tempfile.mkdtemp(prefix="as-smoke-")
    sess = build_chat_session(ws, args.model, skills_root=str(REPO / "agentic_studio" / "skills"),
                              capabilities=[], session_id="smoke")
    kinds: Counter[str] = Counter()
    reasoning, text, tool_args = [], [], []
    try:
        for ev in sess.prompt(PROMPT):
            kinds[ev.type] += 1
            {"reasoning_delta": reasoning, "text_delta": text,
             "tool_args": tool_args}.get(ev.type, []).append(ev.text)
    finally:
        sess.close()

    body, think, targs = "".join(text), "".join(reasoning), "".join(tool_args)
    answer = Path(ws, "answer.txt")
    written = answer.read_text(encoding="utf-8") if answer.is_file() else None
    usage = kinds.get("usage", 0)

    notes: list[str] = []
    checks: list[tuple[str, bool, str]] = [
        ("回合跑通（有 agent_end，无 error）",
         kinds.get("agent_end", 0) == 1 and not kinds.get("error"),
         f"事件 = {dict(kinds)}"),
        ("工具真的执行了（文件落盘且内容正确）",
         written is not None and written.strip() == "42",
         f"answer.txt → {written!r}" if written is not None else "文件不存在"),
        ("工具参数流式可见（tool_args 增量）",
         kinds.get("tool_args", 0) > 1 and "answer.txt" in targs,
         f"{kinds.get('tool_args', 0)} 片 → {targs[:70]}"),
        ("正文正确（认出 2×3×7）",
         all(x in body for x in ("2", "3", "7")),
         body.replace("\n", " ")[:90]),
        ("用量/成本已记账",
         usage == 1,
         f"usage 事件 = {usage}"),
    ]
    if not args.no_thinking_check:
        think_detail = (f"{len(reasoning)} 片 → {think[:70].replace(chr(10), ' ')}"
                        if reasoning else "无思考分片")
        if not eff:
            checks.append(("思考总闸生效（关档→必无思考）", not reasoning, think_detail))
        elif eff in ("high", "max"):
            checks.append(("思考外露（high/max→必有分片）", bool(reasoning), think_detail))
        else:  # low：模型可自行跳过思考，只报告不判定
            notes.append(f"思考外露（low 档不判定）        {think_detail}")
        checks.append((
            "思考不混进正文（分流干净）",
            not think or think[:40] not in body,
            "reasoning 与 text 分属不同事件流",
        ))

    print(f"{'':7}{'检查项':<32} 实测")
    failed = 0
    for label, ok, detail in checks:
        failed += not ok
        print(f"{_fmt(ok)} {label:<32} {detail}")
    for n in notes:
        print(f"[note] {n}")

    print(f"\n工作区：{ws}")
    print("结论：" + ("全部通过" if not failed else f"{failed} 项失败"))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
