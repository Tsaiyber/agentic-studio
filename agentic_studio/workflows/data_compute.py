"""数据计算骨架（B1，最小可跑）——**第二个 workflow 骨架**。见 docs/data-compute-skeleton.md。

五阶段的最小**确定性**实现：组织数据(inputs 落盘) → 受控计算(ComputeSandbox) → 输出(确定性
grounded 报告 + 溯源)。了解数据(research-loop)与 LLM 组织输出(writing-microloop)是可选增强
（需模型），本最小版把输出做成确定性装配——数字来自 `compute/outputs`、来源在 manifest，
**构造即有据**（计算 grounding：结果⊆计算⊆输入、可复现）。对照写作骨架 grounded_brief.run_brief。
"""

from __future__ import annotations

from pathlib import Path

from agentic_studio.infra.compute import ComputeSandbox


def _provenance(manifest: dict) -> str:
    """溯源段（计算 grounding）：代码/输入/结果指纹 —— 第三方可复核"这个数怎么来的"。"""
    ins = "；".join(f"{k}=`{v}`" for k, v in (manifest.get("inputs") or {}).items()) or "（无）"
    outs = "；".join(f"{k}=`{v}`" for k, v in (manifest.get("outputs") or {}).items()) or "（无）"
    return (
        "## 溯源（计算 grounding）\n"
        f"- 代码指纹：`{manifest.get('code_sha256')}`\n"
        f"- 输入指纹：{ins}\n"
        f"- 结果指纹：{outs}\n"
        "- 完整溯源清单：`compute/manifest.json`（同输入+同代码+同环境 → 同结果，可复核）\n"
    )


def run_compute_brief(
    inputs: dict[str, str],
    code: str,
    workspace: str,
    *,
    title: str = "计算报告",
    timeout: int = 120,
) -> dict:
    """组织数据 → 受控计算 → 确定性 grounded 输出（结果+溯源落 workspace，返回路径与 outputs）。

    inputs：{文件名: 内容}（已组织好的输入，落 `compute/inputs/`）。
    code：纯计算代码（读 `inputs/`、写 `outputs/`；在擦净 env 的受控沙箱里跑，读不到 DSN/密钥）。
    """
    ws = Path(workspace)
    sb = ComputeSandbox(workspace, timeout=timeout)
    for name, content in inputs.items():   # ① 组织数据
        (sb.inputs / name).write_text(content, encoding="utf-8")
    res = sb.run(code)                      # ② 受控计算（③ 环境擦净由 sandbox 保证）
    manifest = res["manifest"]

    # ④ 输出：确定性装配（数字全部来自 compute/outputs，不经 LLM，构造即有据）
    parts = [f"# {title}\n"]
    if not res["ok"]:
        parts.append(f"> ⚠️ 计算失败：{(res['stderr'] or '')[:500]}\n")
    parts.append("## 结果\n")
    for name in sorted(manifest.get("outputs") or {}):
        body = (sb.outputs / name).read_text(encoding="utf-8", errors="replace")
        parts.append(f"### {name}\n```\n{body[:2000]}\n```\n")
    if manifest.get("stdout"):
        parts.append(f"## 计算输出(stdout)\n```\n{manifest['stdout'][:2000]}\n```\n")
    parts.append(_provenance(manifest))
    manuscript = "\n".join(parts)
    mp = ws / "manuscript.md"
    mp.write_text(manuscript, encoding="utf-8")
    return {
        "ok": res["ok"],
        "manuscript_path": str(mp),
        "manifest_path": str(ws / "compute" / "manifest.json"),
        "outputs": sorted(manifest.get("outputs") or {}),
        "stdout": manifest.get("stdout", ""),
    }
