# 打包与分发（桌面 exe）

发布形态：**Tauri exe（Rust 壳）+ 打包好的 Python 引擎 sidecar**。Rust 壳启动时拉起 sidecar
（`AGENTIC_SERVE_CMD` 或 Tauri externalBin），前端经本地 REST+WS 调它（见 `desktop/README.md`）。

## 1. 打引擎 sidecar（PyInstaller）

入口 `agentic_studio/server/__main__.py`（`python -m agentic_studio.server`，env 配置 AS_HOST/AS_PORT/AS_MODEL/AS_WORKSPACE_ROOT/AS_SKILLS_DIR）。

```powershell
# 装打包依赖
uv pip install --python .\.venv\Scripts\python.exe "pyinstaller>=6"
# 打单文件 exe（产物在 packaging\dist\agentic-studio-engine.exe）
.\.venv\Scripts\python.exe -m PyInstaller packaging\engine.spec --noconfirm `
  --distpath packaging\dist --workpath packaging\build
# 冒烟
$env:DEEPSEEK_API_KEY="..."; packaging\dist\agentic-studio-engine.exe   # 然后 curl http://127.0.0.1:8765/health
```

**关键取舍（spec 里 excludes）**：排除 `torch / sentence-transformers / transformers /
sklearn / scipy / matplotlib / seaborn / docling`。原因：这些（尤其 torch 几个 GB）是 exe 体积
的大头，而 demo 主路径 **grounded-writing @cropland / metric-query 走 DB（MetricStore），
不依赖 bge-m3 语义检索**。排除后 exe 量级可控。

**已知需要照看**：langchain/deepagents/pydantic 动态 import 多——spec 用 `collect_all` 兜底；
若运行期报 `ModuleNotFoundError`，把缺的包加进 spec 的 `collect_all` 列表或 `hiddenimports`。
SKILL.md/yaml 与 prompts/*.md 已作 `datas` 带入。

## 2. 重新启用语义检索（不拖回 torch）—— fastembed-rs

排除 torch 后 `semantic_search`（bge-m3）不在 exe 里。要在打包后仍支持语义检索，用
**fastembed-rs**（已 spike 验证：`Bgem3Embedding` 量化模型 ~544MB、1024 维、中↔英召回成立、
ONNX 无 torch）。集成路径：

1. maturin 建一个 PyO3 模块包 `fastembed`（crate）的 `Bgem3Embedding`，导出 `embed(texts)->list[list[f32]]`。
2. 在 `infra/corpus/embed.py` 给 `Embedder` 加一个 `backend="fastembed"` 分支（保持
   1024 维 + normalize 的同一接口；`cosine_topk`/`mmr_topk`/`.npz` 缓存格式不变）。
3. **用 fastembed 重算一遍文档向量**（不可与旧 sentence-transformers 的 `.npz` 混用——
   query 与 doc 必须同一 encoder），跑 `largedoc_retrieval_probe` 量 R@5 对比确认不退化。
4. 打包时把 onnxruntime + 量化模型作 sidecar 资源带上（或首次运行下载）。

> 现状：feasibility 已证（见 memory `desktop-app-architecture`），完整集成是独立一步（会改
> 已提交的向量缓存、需重算语料），未并入本批。

## 3. 把 sidecar 接进 Tauri

两种方式：
- **开发**：设 `AGENTIC_SERVE_CMD` 指向本机 `python -m agentic_studio.cli serve` 或上面的 exe。
- **分发**：把 `agentic-studio-engine.exe` 作 Tauri [externalBin（sidecar）](https://v2.tauri.app/develop/sidecar/)
  打进 bundle，Rust 壳 spawn 它（替换 `src-tauri/src/lib.rs` 的 spawn 命令为 sidecar 名）。

## ⚠️ 路径坑

仓库路径含空格+`&`（`Agent Cutting-Edge R&D`）。`cargo`/`pyinstaller` 实测不受影响（会正确引用），
但 **npm 脚本**会碎路径——故 `desktop` 的 `before*Command` 已改 node 直调 vite。详见 `desktop/README.md`。
