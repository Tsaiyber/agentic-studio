# Agentic Studio — 桌面壳（Tauri v2）

Rust 壳 + Web 前端 + Python 引擎 sidecar。Rust 负责窗口与**拉起/监督 Python 引擎**；
前端经本地 REST + WebSocket 调引擎（`agentic_studio/server/app.py`，默认 `http://127.0.0.1:8765`）。

## 运行（开发）

需要：Node + Rust（cargo）+ 能跑 `agentic-studio serve` 的 Python 环境（含 `desktop` extra）。

```powershell
# 1) 装前端依赖（在 desktop/ 内）
npm install

# 2) 让 Rust 壳能拉起引擎：设环境变量为本机能跑 serve 的命令
#    （本机 python 经 uv/venv、不在 PATH，故显式指定）
$env:AGENTIC_SERVE_CMD = "<repo>\.venv\Scripts\python.exe -m agentic_studio.cli serve --port 8765"

# 3) 起桌面 app（自动 vite dev + cargo build + 开窗 + 拉起 sidecar）
npm run tauri dev
```

不设 `AGENTIC_SERVE_CMD` 时，壳会尝试 `agentic-studio serve --port 8765`；若不在 PATH，壳不崩、
前端显示「引擎未连接」，此时也可**自己另起**引擎：`agentic-studio serve`（或 `uv run agentic-studio serve`）。

> 纯前端调试：`node node_modules/vite/bin/vite.js` 起 vite，再用浏览器开 `http://localhost:1420`
> （前端不耦合 Tauri，浏览器里也能连引擎）。

## ⚠️ 路径坑（本仓库当前目录）

仓库路径含**空格和 `&`**（`Agent Cutting-Edge R&D`）。Windows 上 `npm run <script>` 经 `cmd.exe`
会把含空格/& 的路径**切碎**（实测 `tsc` 被解析成 `E:\Project\Tsaiyber\typescript\...`）。规避：

- `tauri.conf.json` 的 `before*Command` 已改为 **`node node_modules/vite/bin/vite.js`**（直接调 node，绕开 npm 脚本壳）。
- 手动构建前端用 `node node_modules/vite/bin/vite.js build`，**别用** `npm run build`。
- 若 `cargo`/`tauri` 在此路径仍出问题，最稳的办法是把仓库放到**无空格、无 `&`** 的路径
  （或建一个不含 `&` 的 junction 指过去）再构建。

## 结构

- `src-tauri/src/lib.rs` — Rust 壳：spawn/监督 sidecar（`AGENTIC_SERVE_CMD` 可覆盖命令）+ `engine_url` 命令 + 退出时 kill 子进程。
- `src/main.ts` — 前端（vanilla TS）：会话侧栏（列/建/切/续/删）、对话流（WS + 工具事件）、workspace 文件树+产物查看（md/png/json）、模型下拉、能力勾选。
- `src/styles.css` — 三栏布局（会话 | 对话 | 工作区）。
