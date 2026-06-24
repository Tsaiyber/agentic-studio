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
| ☐ | `@` 文件提及（列工作区文件→插入引用） `[FE]` | ChatPane / 新 mention 组件 | 输入 @ 弹文件列表、选中插入 |
| ☐ | `/` 命令 + skill 选择器（列 /skills→插入） `[FE]` | ChatPane / 新 slash 组件 | 输入 / 弹技能、选中插入 |
| ☐ | 附件拖拽（图片/PDF） `[FE]`（后端已有 multipart 上传） | ChatPane | 拖入文件→带进消息 |

依赖：评估 `CopilotChatInput` 的 slot（toolsMenu 已用）能否插这些；不够则自定义 input slot。数据用现有 `/files`、`/skills`。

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
| ☐ | **引擎出 sub-agent 活动事件**（swarm spawn/子任务→AG-UI 事件） `[BE]` | swarm runtime + `server/app.py` /agui 映射 | 子 agent 活动可被前端收到 |
| ☐ | sub-agent 卡（活动卡、可折叠子会话） `[FE]` | 新 `SubAgentCard.tsx` | swarm 任务前端可见 |
| ☐ | **内联权限**：ApprovalGate→AG-UI HITL 事件 + 前端 approve/deny(once/always) `[BE]+[FE]` | ApprovalGate + /agui + 新 Permission 组件 | 权限请求内联批/拒、回传生效 |
| ☐ | 交互提问 radio/checkbox/text（Elicitation/HITL） `[BE]+[FE]` | /agui + 新 Question 组件 | agent 提问可答、回传 |

依赖：**最重**——需后端把 swarm 活动 + ApprovalGate + 提问暴露成 AG-UI 事件（HITL）。建议放后。

## P5 — 命令面板 + 设置细化 + 状态（规模化时）
| | 任务 | 文件 | 验收 |
|---|---|---|---|
| ☑ | `⌘K` 命令面板：搜会话/切换/命令(新建/主题/开关面板/设置) `[FE]` | `CommandPalette.tsx`(手搓·不引 cmdk) + App 接 ⌘K 监听/按钮 | ⌘K 唤出、搜索 + 方向键 + Enter/Esc |
| ◐ | （精修·deferred）设置抽屉 → 两栏(菜单+详情) `[FE]` | `SettingsDrawer.tsx` | 当前单栏分组够用，规模化再两栏 |
| ◐ | （deferred）状态迁 Jotai（面板/会话多起来再做） `[FE]` | 新 `atoms/` | 现 React state 够用 |

## 横切决策
- **shadcn/Tailwind**：不强制全量迁移。当前手搓 CSS + 直角细线已达观感；shadcn 的价值在复杂组件复用（Dialog/Popover/Command/Switch）。**P5 引 cmdk（本就独立）**，其余按需单点引入，不重写已成的 chrome。
- **生成式 UI 协议（A2UI/MCP-UI）**：暂不做（ui-design §7），留触发式升级。

## 建议执行顺序
**P0剩(CopilotChat对齐) → P1(卡片overlay) → P2(composer) → P3(富工具) → P4(sub-agent/权限，含后端) → P5。**
P1 无后端依赖、用户点名，**优先**。
