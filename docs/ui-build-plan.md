# 桌面 UI 构建计划（planning）

> [ui-design.md](ui-design.md) 定"做什么"（交互设计 + 协议判断）；本文定"怎么做、什么顺序"——
> 把设计拆成可执行阶段，每阶段列**任务 / 改动文件 / 验收 / 依赖**。
> 已实现底座见 [ui-plan.md](ui-plan.md)（Phase A–D：壳/会话/数据面板/设置/@文件/权限闸/打包）。

**状态**：☑ 已做 · ◐ 进行中 · ☐ 待做
**美术调性已定**：直角 · 极细边框 · 极简；暗=黑底绿线等宽 / 亮=白底红线衬线（见 ui-design §1b）。
**前后端约定**：纯前端任务标 `[FE]`；需引擎出 AG-UI 事件的标 `[BE]`。dev 用 `npm run dev`(HMR)；提交前 `node node_modules/typescript/bin/tsc -b && node node_modules/vite/bin/vite.js build` 过一遍；只在 `feat/desktop-app` 提交。

---

## P0 — 美术调性落地
| | 任务 | 文件 | 验收 |
|---|---|---|---|
| ☑ | styles.css 重铸：双调性 token、直角、细线、字体随主题 | `desktop/src/styles.css` | dark/light 切换两种气质；全直角；边框细 |
| ☑ | **中栏 CopilotChat 对齐**：覆写其 shadcn 语义变量(radius→0、border/input/ring→--line、面/字→我们 token、font→我们字体)，映射到随主题切换的 token `[FE]` | `desktop/src/copilot-theme.css` + ChatPane 引入 | 中栏直角·彩色细边框·黑白面字，与 chrome 一致 |

> 实现：CopilotKit v2 在 `[data-copilotkit]`(明) / `.dark [data-copilotkit]`(暗) 下定义 shadcn 语义变量；`copilot-theme.css` 用同特异性选择器 + 后引入覆写，值引我们的 `--bg/--fg/--panel/--line/--font` 故暗/亮自动跟随。

## P1 — 数据/产物面板：卡片 → 全窗 overlay（ui-design §4，用户点名）
| | 任务 | 文件 | 验收 |
|---|---|---|---|
| ☑ | tree → **产物卡网格**（类型图标+名+大小） `[FE]` | `desktop/src/DataPanel.tsx` | 产物以卡片列出 |
| ☑ | 点卡 → **全窗 overlay** 放大占满；类型化渲染(md/plot/表/图/text)；Esc/✕ 关 `[FE]` | DataPanel + styles(`.card-grid/.card/.viewer-overlay`) | 点卡铺满全窗；各类型都能看；Esc 关 |
| ☐ | （进阶·deferred）Tauri 多窗 pop-out 独立窗 `[FE]` | src-tauri + DataPanel | 可弹独立窗贴着看 |

依赖：无（用现有 `/files`、`/raw`）。**最快见效、无后端依赖——建议先做。**

## P2 — composer 全套（ui-design §3）
| | 任务 | 文件 | 验收 |
|---|---|---|---|
| ◐ | `@` 文件提及（输入即弹文件列表→插入引用） `[FE]` | 自定义 textArea slot | deferred·受限（见下） |
| ◐ | `/` 命令 + skill 选择器 `[FE]` | 自定义 textArea slot | deferred·受限（见下） |
| ◐ | 附件拖拽（图片/PDF） `[FE]` | ChatPane | deferred（见下） |

**已调研结论（deferred·受限）**：`CopilotChatInput` 暴露 `toolsMenu` + `attachments/onAddFile` slots，但**无原生 @mention/slash、也不暴露"向输入框插入文本"的 API**。typed @// 须自定义 `textArea` slot——脆、本机无法浏览器验收、易碰坏已确认可用的中栏聊天，故暂缓。附件 props 在，但要真有用需后端把附件喂 agent + 模型支持视觉（deepseek-chat 非视觉）。**当前替代已覆盖核心诉求**：composer「+」(toolsMenu→Resources 弹窗)能组织 workspace / 挂文件夹·DB·URL，agent 可读工作区文件；技能经会话能力开关启用。后续上 typed composer 时按 ui-design §3 做自定义 input slot 并浏览器验收。

## P3 — 富工具渲染（ui-design §3）
| | 任务 | 文件 | 验收 |
|---|---|---|---|
| ☑ | tool-card 框架：通配 `name:"*"` 渲染器，任意 tool call 结构化卡片(名/状态/参数/结果折叠) `[FE]` | `desktop/src/toolRenderers.tsx`(toolCardRenderer) + ChatPane 注册 | 工具调用可读、分类清晰 |
| ☑ | 编辑(inline diff，old/new 彩色左边框区分)、单一显著参数(命令/路径/查询)直显、其余折叠 JSON、结果折叠 `[FE]` | toolRenderers(ToolArgs/ToolCard) + styles(.tool-card/.tool-diff) | edit 显 diff、各类参数可读 |
| ◐ | （精修·deferred）Shiki 语法高亮 + 行号 / bash ANSI 上色 `[FE]` | 引入 shiki | 当前用等宽 pre + diff 左边框，已可读；高亮作增强 |

依赖：工具事件已走 AG-UI(tool_start/args/end)，args 经 tool_end 透传；edit 的 old_string/new_string 已在 args 内（无需后端改）。Shiki(WASM,较重)作触发式精修。

## P4 — sub-agent 卡 + 内联权限/提问（ui-design §3，接 swarm + ApprovalGate）
| | 任务 | 文件 | 验收 |
|---|---|---|---|
| ☑ | sub-agent 活动可见：deepagents `task`(子 agent 委派)**已作 tool 事件流过** /agui → 前端可收 | engine 现状（无需改） | task 调用在流里 |
| ☑ | **sub-agent 卡**：`task` 专用渲染器（子 agent 徽标 + 委派描述 + 结果折叠，虚线彩边） `[FE]` | `toolRenderers.tsx`(subAgentRenderer) + ChatPane 注册 + styles(.subagent-card) | 委派以专用卡显示 |
| ☐ | **内联权限** approve/deny(once/always) `[BE]+[FE]` | ApprovalGate→interrupt + /agui + Permission 组件 | deferred（见下） |
| ☐ | 交互提问 radio/checkbox/text `[BE]+[FE]` | /agui + Question 组件 | deferred（见下） |

依赖/结论：sub-agent 卡已成（task 委派本就走 tool 事件）。**内联权限 + 交互提问 = 真 HITL 往返**，仍 deferred——往返**必须浏览器验收**、且深度纠缠 worker 线程↔SSE 桥 + 有死锁风险，盲建会挂起的 interrupt 比没有更糟。现有 **WS 路径的 ApprovalGate 仍可用**（老 P3，未回退）。

### P4 HITL 精确实现设计（2026-06-28，**开箱即建**，留待与用户在场、能浏览器验收的会话执行）
复用现有同步 `ApprovalGate`（`infra/approval.py`），不引 LangGraph interrupt/checkpoint-resume（过重）；改"发事件 + 阻塞等决策"，**带超时兜底 → 失败即 auto-deny（不永久挂）**：
1. **ApprovalGate 扩展**：`set_emitter(emit)`；`decide()` 命中 gated → 生成 `req_id`、`emit(req_id,name,args)`、`threading.Event.wait(120s)`：超时返 False(deny)、否则取 `resolve()` 存的决策。`resolve(req_id, ok)` set 事件。保留旧 `set_approver` 兼容 WS。**可单测**（resolve 解阻塞 / 超时 deny）。
2. **engine 桥**：把 aprompt 的事件队列 `put` 暴露给 gate 的 emitter → approver(worker 线程)能把 `SessionEvent(type="approval_request", data={req_id,name,args})` 推进流。
3. **/agui**：`approval_request` → AG-UI `CustomEvent`(name="approval_request", value=payload)。
4. **POST `/sessions/{sid}/approve`** `{req_id, decision}` → `holder.approval_gate.resolve(...)`。
5. **gated_tools**：`AS_APPROVAL=1` 或设置开关 → `gate.gated_tools={"*"}`（审一切）。
6. **前端**：`@ag-ui/client` `agent.subscribe({onCustomEvent})` 收 approval_request → 渲 Permission 卡(approve/deny[once/always]) → POST /approve；交互提问同构(用 question 事件 + radio/checkbox/text)。
- **安全**：任一环坏 → 120s 超时 auto-deny，**失败即安全**(gated 工具被拒、不崩、可恢复)，故带此兜底后即便未浏览器验收也可安全合入；但 happy-path 仍须你验。
- **验收**：开审批模式 → agent 调 gated 工具 → 前端弹卡 → approve 放行 / deny 回拒绝 ToolMessage / 不响应 120s 后 auto-deny。

## P5 — 命令面板 + 设置细化 + 状态（规模化时）
| | 任务 | 文件 | 验收 |
|---|---|---|---|
| ☑ | `⌘K` 命令面板：搜会话/切换/命令(新建/主题/开关面板/设置) `[FE]` | `CommandPalette.tsx`(手搓·不引 cmdk) + App 接 ⌘K 监听/按钮 | ⌘K 唤出、搜索 + 方向键 + Enter/Esc |
| ◐ | （精修·deferred）设置抽屉 → 两栏(菜单+详情) `[FE]` | `SettingsDrawer.tsx` | 当前单栏分组够用，规模化再两栏 |
| ◐ | （deferred）状态迁 Jotai（面板/会话多起来再做） `[FE]` | 新 `atoms/` | 现 React state 够用 |

## 横切决策
- **shadcn/Tailwind**：未全量迁移。手搓 CSS + 直角细线已达观感；命令面板也手搓（未引 cmdk），免装依赖、更贴极简风。后续复杂组件按需单点引，不重写已成 chrome。
- **生成式 UI 协议（A2UI/MCP-UI）**：暂不做（ui-design §7），留触发式升级。

## 增补（2026-07-06，随能力拆解改造）
- **判断队列可裁决**（飞行员驾舱升级）：每条判断项加「✓ 处理 / ✕ 忽略」按钮 →
  `POST /sessions/{sid}/judgments/{item_id}`（确定性写 `judgment_queue.json` 的 status 流转，
  **不触发 agent/LLM、无 HITL 往返死锁风险**，API 可测；区别于 P4 的审批往返）。处置后自动刷新、
  已裁决项从队列消失。落点：`JudgmentQueue.tsx` + `server/app.py::resolve_judgment` + `test_agui`。
- **能力开关有语境**：设置面板能力/工作流开关显示 kind 徽标（workflow/能力，描边不填充）+ 描述
  （取 `/skills`，building-block 原语因不在 mountable 故不显示）。落点：`SettingsDrawer.tsx`。

## 完成情况（2026-06-25，按"合理顺序"执行 /goal）
**已实现 + tsc/vite 构建通过 + 提交**：
- **P0** 美术调性（styles + CopilotChat 对齐）✅
- **P1** 数据面板 卡片→全窗 overlay ✅
- **P3** 富工具渲染（通配工具卡 + edit diff）✅
- **P5** ⌘K 命令面板（手搓）✅
- **P4 部分**：sub-agent 卡（task 专用渲染器）✅

**deferred·有据**（非偷懒，是受限/需浏览器验收，已在各阶段注明）：
- **P2 typed composer（@///附件）**：CopilotKit v2 输入无原生 mention/slash、不暴露插文本 API；须自定义 textArea slot，脆且本机无法浏览器验收。核心诉求已由「+」组织 workspace 覆盖。
- **P4 内联权限 + 交互提问**：真 HITL 往返，须 ApprovalGate 改 LangGraph `interrupt()` + /agui interrupt 事件 + 浏览器验收；现有 WS ApprovalGate 仍可用。
- **精修**：P3 Shiki 高亮、P5 设置两栏、Jotai 迁移。

> 执行顺序实际：P0 → P1 → P3 → P5 → P4(部分) → 文档化 deferred。把"可编译验证、无后端依赖、不碰坏已成中栏"的先做（合理顺序），把"需浏览器验收/实质后端往返"的明确 deferred。
