# PyInstaller spec —— 把引擎 sidecar 打成单文件 exe（agentic-studio-engine）。
# 用法（repo 根）：  .venv\Scripts\pyinstaller packaging\engine.spec --noconfirm
# 关键取舍：排除 torch/sentence-transformers/transformers 等（语义检索 embed 不进 exe，
# 见 docs/packaging.md；将来用 fastembed-rs 重新启用，不必拖回 torch 几个 GB）。
import os

from PyInstaller.utils.hooks import collect_all

# PyInstaller 把脚本/相对路径按 spec 所在目录解析；锚到 repo 根（= packaging/ 的上级）。
ROOT = os.path.dirname(SPECPATH)  # noqa: F821 —— SPECPATH 由 PyInstaller 注入

datas, binaries, hiddenimports = [], [], []
hiddenimports += ["langgraph.checkpoint.sqlite"]  # SqliteSaver（动态 import，collect 抓不到）

# langchain/deepagents/mirage/pydantic 等大量动态 import → collect_all 一网打尽
for pkg in (
    "deepagents", "langchain", "langchain_core", "langgraph",
    "langchain_anthropic", "langchain_openai",
    "mirage", "fastapi", "starlette", "uvicorn", "pydantic", "pydantic_core",
    "anthropic", "openai", "multipart",
    "ag_ui",  # AG-UI 协议（/agui SSE 端点；ag_ui.core/encoder 动态用）
):
    try:
        d, b, h = collect_all(pkg)
        datas += d
        binaries += b
        hiddenimports += h
    except Exception:  # noqa: BLE001 —— 缺某包不致命
        pass

# 能力/plugin 的 SKILL.md/yaml + prompts/*.md 作数据带上（运行期要读）
datas += [
    (os.path.join(ROOT, "agentic_studio/skills"), "agentic_studio/skills"),
    (os.path.join(ROOT, "agentic_studio/prompts"), "agentic_studio/prompts"),
]

# 重依赖不进 exe（demo 路径 grounded-writing@cropland 走 DB，不用 bge-m3/torch）
excludes = [
    "torch", "sentence_transformers", "transformers", "sklearn",
    "scipy", "matplotlib", "seaborn", "docling", "tensorboard",
]

a = Analysis(
    [os.path.join(ROOT, "agentic_studio/server/__main__.py")],
    pathex=[ROOT],
    datas=datas,
    binaries=binaries,
    hiddenimports=hiddenimports,
    excludes=excludes,
    noarchive=False,
)
pyz = PYZ(a.pure)
# onefile：把 binaries/datas 直接塞进 EXE（不接 COLLECT）即单文件
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name="agentic-studio-engine",
    console=True,
    upx=False,
)
