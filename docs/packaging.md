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

## 3. 将 sidecar 接入 Tauri（已接线）

引擎 exe 已作为 **Tauri externalBin** 捆入 bundle：

- `tauri.conf.json`：`bundle.externalBin = ["binaries/agentic-studio-engine"]`。构建前把
  `packaging/dist/agentic-studio-engine.exe` 拷成带目标三元组的名字：
  `desktop/src-tauri/binaries/agentic-studio-engine-x86_64-pc-windows-msvc.exe`
  （三元组取 `rustc -vV` 的 host；该目录已 gitignore）。
- `src-tauri/src/lib.rs` 的 `spawn_sidecar` 三级优先：
  1) env `AGENTIC_SERVE_CMD`（开发，指向 `agentic-studio serve` 或本机 exe）；
  2) **主程序旁的捆绑 exe**（externalBin 在打包/release 里把它放到主程序同目录）→ 独立分发；
  3) 回退 `agentic-studio serve --port 8765`（目标机装了 Python 包时）。

## 3.1 构建桌面应用（已验证）

```powershell
# 1) 先打引擎 exe（§1）并拷入 binaries/（带三元组名）
cp packaging\dist\agentic-studio-engine.exe `
   desktop\src-tauri\binaries\agentic-studio-engine-x86_64-pc-windows-msvc.exe
# 2) 构建。注意：仓库路径含 & → WiX(.msi) 的 candle.exe 会失败，只打 NSIS：
cd desktop
node node_modules/@tauri-apps/cli/tauri.js build --bundles nsis
```

产物（已实测 exit 0）：
- **便携版**：`src-tauri/target/release/desktop.exe`（壳）+ 同目录 `agentic-studio-engine.exe`（引擎）
  —— 整个 `release/` 目录拷走即可跑，双击 `desktop.exe`。
- **安装包**：`src-tauri/target/release/bundle/nsis/Agentic Studio_0.1.0_x64-setup.exe`（约 115MB，
  含 UI 壳 + 引擎 sidecar；目标机无需 Python）。

> `.msi`（WiX）在本仓库路径（含 `&`）下 `candle.exe` 失败——用 `--bundles nsis` 绕开（NSIS 不走 WiX）。
> 运行需 LLM key：引擎读 `.env`/环境变量（同 `serve`）。

## 4. 路径约束

本仓库路径含空格与 `&`（`Agent Cutting-Edge R&D`）。实测 `cargo` 与 `pyinstaller` 不受影响（能正确引用路径），但 npm 脚本会切碎该路径，因此 `desktop` 的 `before*Command` 已改为以 node 直接调用 vite。详见 `desktop/README.md`。
