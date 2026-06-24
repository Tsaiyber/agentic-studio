# 对标 OpenAI Codex（codex-rs）—— 模块/功能差距分析

> 参考：`../codex`（openai/codex，commit c14623d）的 codex-rs ~90 crate。
> 定位差异：**Codex = 通用编码 agent（终端 CLI + 桌面 app + ChatGPT 云）**；
> **我们 = 文档生产 studio（deepagents/LangGraph，单机、无云/无多用户）**。
> 故按**功能能力**对标，不逐 crate 比。✅=已有 · ➕=缺且值得补 · ⛔=缺但不在我们范围 · ★=我们的差异化优势。

## 一、已覆盖（实现不同、功能对位）
| 能力 | Codex crate | 我们 |
|---|---|---|
| ✅ Agent 循环/状态/历史 | core, codex-client, state, message-history, thread-store | deepagents_engine + core/state + LangGraph checkpoint(SqliteSaver) + session |
| ✅ 轨迹/回放 | rollout, rollout-trace, response-debug-context | `infra/trajectory.py` + `core/trajectory.py` |
| ✅ 桌面后端 IPC | app-server(+protocol/transport/uds/stdio) | `server/app.py` FastAPI REST+WS+**AG-UI SSE**（不同传输，对位） |
| ✅ MCP（客户端） | rmcp-client, codex-mcp | `infra/mcp_adapter.py` + `mcp_client.py` |
| ✅ 模型 provider | model-provider(-info), models-manager | `infra/providers/` + `llm.py`（deepseek/anthropic/openai） |
| ✅ 技能 | skills, core-skills | `skills/` + 能力开关 |
| ✅ 记忆 | memories | `infra/memory.py` |
| ✅ 编辑/补丁 | apply-patch | deepagents edit + Mirage VFS |
| ✅ UI | tui（终端） | `desktop/`（Tauri+React+CopilotKit，GUI，★更前） |
| ✅ 配置/提示 | config, prompts, features, protocol | session config + `prompts/` + .env |

## 二、缺且值得补（➕，按优先级）
| 优先 | 能力 | Codex crate | 现状 & 建议 |
|---|---|---|---|
| **高** | **Git 集成** | git-utils | 无。Palot/Codex 都有 commit/diff/branch/PR。我们的"review/diff 面板"(ui-build-plan 后续)需要它。**建议**：引擎加 git 工具 + 前端 review 面板。 |
| **高** | **沙箱 + 执行策略** | sandboxing, linux-sandbox, windows-sandbox-rs, bwrap, execpolicy | 无（只有 `approval.py` 人审闸）。若跑 shell/不可信工具，缺 OS 级隔离 + 声明式 allow/deny 策略。**建议**：至少加 execpolicy 式命令白/黑名单；OS 沙箱看是否真要跑任意命令。 |
| **中** | **Shell/exec 工具** | exec, exec-server, shell-command, shell-escalation | 我们偏文档生产，无通用 shell 执行工具。若要"能跑命令/代码"，缺。**建议**：按需加受控 exec 工具（配合上面的策略/沙箱）。 |
| **中** | **文件监听** | file-watcher | 无。DataPanel 现靠手动 ⟳。**建议**：watch workspace → 产物变更自动刷新卡片（live）。 |
| **中** | **Hooks（生命周期钩子）** | hooks | 无。pre/post 工具、事件钩子利于扩展（Claude Code 也有 hooks）。**建议**：在引擎加 hook 点。 |
| **中** | **本地模型** | ollama, lmstudio | 只有云 provider。**建议**：加 ollama/lmstudio provider（离线/隐私）。 |
| **中** | **密钥管理** | secrets, keyring-store | 用 .env 明文。**建议**：接 OS keyring 存 API key（比明文安全）。 |
| **低** | **文件搜索工具** | file-search | deepagents 有基础 grep/glob；Codex 有专门高性能搜索。够用，存疑再补。 |
| **低** | **暴露为 MCP server** | mcp-server | 我们只是 MCP 客户端。把自己暴露成 MCP server 可被别的 agent 调用。 |
| **低** | **从别的 agent 迁移** | external-agent-migration, external-agent-sessions | 导入 Claude Code/Cursor 配置/历史（Palot 也做）。锦上添花。 |
| **低** | **可观测性** | otel, analytics, feedback | 有 trajectory；otel 链路追踪利于调试。 |
| **研究** | **code-mode（代码即行动）** | code-mode(+host/protocol) | agent 写并运行代码作为动作空间。先进范式，研究性。 |

## 三、缺但**不在我们范围**（⛔，刻意不做）
- **ChatGPT 云 / 云任务 / 协作**：chatgpt, cloud-tasks(+client/mock), cloud-config, collaboration-mode-templates, connectors, backend-client, codex-backend-openapi-models, responses-api-proxy。——我们单机、无云、无多用户。
- **实时语音**：realtime-webrtc。——非目标。
- **登录/身份（OpenAI 账号体系）**：login, agent-identity, agent-graph-store, install-context, codex-home。——我们用 .env 密钥即可。
- **OS 专属底层**：linux-sandbox, windows-sandbox-rs, bwrap, uds, stdio-to-uds, process-hardening, network-proxy, terminal-detection, arg0 等。——Rust/传输实现细节，我们栈用不上（除沙箱思想见上）。

## 四、我们有而 Codex 没有（★ 差异化优势）
- **组合代数**（unit ⊂ capability ⊂ workflow + 声明↔涌现 双轴）：`core/{unit,index,judgment,task}`——结构化能力组织，Codex 无对等抽象。
- **文档生产领域工作流**：grounded_brief / grounded_write（数字护栏、确定性图表、tracked-changes）——我们的北极星，Codex 不做。
- **Mirage VFS 挂载**：把文件夹 / Postgres / URL / git 挂进会话当 VFS（`infra/resources.py` + mirage_backend）——Codex 无此统一资源挂载。
- **swarm 动态多 agent** + research/fanout：`infra/swarm/` + `research/fanout.py`。
- **AG-UI 标准协议前端** + 富 GUI（直角极简调性、卡片→overlay、⌘K、工具卡）——Codex 桌面闭源、开源只有 TUI。

## 五、建议落点（若要补）
近期高价值且和现有计划衔接：**Git 集成 + review/diff 面板**（接 ui-build-plan 的 review 设想）、**file-watcher 让 DataPanel 自动刷新**、**execpolicy 式命令策略**（配合已有 ApprovalGate）。本地模型(ollama)/keyring/hooks 视需要排期。其余 ⛔ 项不做。
