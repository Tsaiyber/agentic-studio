# 打包与分发（桌面可执行程序）

发布形态为 Tauri 可执行程序（Rust 外壳）加打包后的 Python 引擎 sidecar。Rust 外壳在启动时拉起 sidecar（经 `AGENTIC_SERVE_CMD` 或 Tauri externalBin），前端经本地 REST 与 WebSocket 调用它（见 `desktop/README.md`）。

## 1. 打包引擎 sidecar（PyInstaller）

入口为 `agentic_studio/server/__main__.py`（即 `python -m agentic_studio.server`，经环境变量 `AS_HOST` / `AS_PORT` / `AS_MODEL` / `AS_WORKSPACE_ROOT` / `AS_SKILLS_DIR` 配置）。

```powershell
# 安装打包依赖
uv pip install --python .\.venv\Scripts\python.exe "pyinstaller>=6"
# 打单文件可执行程序（产物位于 packaging\dist\agentic-studio-engine.exe）
.\.venv\Scripts\python.exe -m PyInstaller packaging\engine.spec --noconfirm `
  --distpath packaging\dist --workpath packaging\build
# 冒烟验证
$env:DEEPSEEK_API_KEY="..."; packaging\dist\agentic-studio-engine.exe   # 随后 curl http://127.0.0.1:8765/health
```

依赖取舍（见 spec 中的 excludes）：排除 `torch`、`sentence-transformers`、`transformers`、`sklearn`、`scipy`、`matplotlib`、`seaborn`、`docling`。原因在于，这些依赖（尤其 torch，体积达数 GB）是可执行程序体积的主要来源，而当前主路径——`grounded-writing @cropland` 与 `metric-query`——经 MetricStore 走数据库，不依赖 bge-m3 语义检索。排除后可执行程序的体积可控。

需注意：langchain、deepagents、pydantic 存在大量动态 import，spec 以 `collect_all` 兜底；若运行期报 `ModuleNotFoundError`，将缺失的包加入 spec 的 `collect_all` 列表或 `hiddenimports`。SKILL.md、yaml 与 `prompts/*.md` 已作为 `datas` 带入。

## 2. 重新启用语义检索（不引入 torch）：fastembed-rs

排除 torch 后，`semantic_search`（bge-m3）不在可执行程序内。如需在打包后仍支持语义检索，可使用 fastembed-rs（已验证可行：`Bgem3Embedding` 量化模型约 544MB、1024 维、中英跨语言召回成立、基于 ONNX 且不依赖 torch）。集成路径：

1. 经 maturin 构建一个 PyO3 模块，封装 fastembed crate 的 `Bgem3Embedding`，导出 `embed(texts) -> list[list[f32]]`。
2. 在 `infra/corpus/embed.py` 中为 `Embedder` 增加 `backend="fastembed"` 分支（保持 1024 维与 normalize 的同一接口，`cosine_topk` / `mmr_topk` 与 `.npz` 缓存格式不变）。
3. 以 fastembed 重新计算全部文档向量（不可与旧的 sentence-transformers `.npz` 混用——query 与 doc 必须使用同一 encoder），运行 `largedoc_retrieval_probe` 对比 R@5，确认无退化。
4. 打包时将 onnxruntime 与量化模型作为 sidecar 资源带上，或在首次运行时下载。

> 现状：可行性已验证（见 memory `desktop-app-architecture`）。完整集成是独立工作项（涉及改动已提交的向量缓存、需重算语料），未并入本批。

## 3. 将 sidecar 接入 Tauri

两种方式：

- **开发**：将 `AGENTIC_SERVE_CMD` 指向本机的 `python -m agentic_studio.cli serve` 或上述可执行程序。
- **分发**：将 `agentic-studio-engine.exe` 作为 Tauri externalBin（sidecar，见 https://v2.tauri.app/develop/sidecar/）打入 bundle，由 Rust 外壳 spawn（将 `src-tauri/src/lib.rs` 的 spawn 命令替换为 sidecar 名）。

## 4. 路径约束

本仓库路径含空格与 `&`（`Agent Cutting-Edge R&D`）。实测 `cargo` 与 `pyinstaller` 不受影响（能正确引用路径），但 npm 脚本会切碎该路径，因此 `desktop` 的 `before*Command` 已改为以 node 直接调用 vite。详见 `desktop/README.md`。
