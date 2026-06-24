# 桌面 UI 交互设计（博采众长综合）

> 输入：通读了上级目录的六个参考——`palot`(桌面 agent GUI 架构)、`cherry-studio`(完整设计系统
> `DESIGN.md`)、`goose`(桌面 UI + MCP-UI 生成式 UI)、`codex`(右面板卡片→overlay)、`ag-ui`(协议+dojo)、
> `copilotkit-generative-ui`(A2UI/MCP-Apps 例)。本文 = 综合出的 UI 交互方案 + 生态协议判断。
> 与 [ui-plan.md](ui-plan.md)（已实现的 Phase A–D）衔接；本文是"做好点"的下一版设计。

---

## 1. 视觉系统：工程底座（保留）+ 美术调性（重定，**不取 Cherry**）

**分两层，别混**——换皮不动结构：

**(a) 工程底座（与外观无关、保留）**：Tailwind v4 + **shadcn/ui**（可任意主题化的组件层）+ **语义 token**（CSS 变量，不写死色值）+ 暗/亮双模。这是工程做法、不是某种"风格"——shadcn 能被主题成任何观感。
- token 集：面 `--bg/--card/--popover/--muted/--accent/--sidebar`；字 `--fg/--fg-secondary/--fg-muted`；线 `--border*/--input/--ring`；语义 `--primary/--destructive/--success/--warning/--info`；半径 `--radius-*`、阴影 `--shadow-*`。
- 组件：shadcn/ui（Button 变体 + 尺寸 / Dialog / Popover / Card / Input / Switch / Sidebar / PageHeader / cmdk）。
- 图标按钮层级（UX 规则、与调性无关、保留）：一组**至多一个**主色，其余 `muted hover:fg` 让位；危险操作不常驻红、靠确认弹窗。
- CopilotChat 保留（自带样式，套 `.dark` 跟随主题）。

**(b) 美术调性（已定 2026-06-25，用户确认"喜欢"）**：直角 · 极细边框 · 极简；**彩色只出现在「边框线」与「标题 logo / focus·active 描边」**，背景与正文一律纯黑白中性（黑就是黑、白就是白，字也黑白）。
- **暗 = 黑客帝国/雷蛇**：纯黑底(#000) · 绿细边框/logo · 等宽字(mono)。
- **亮 = 编辑感**：纯白底 · 红细边框/logo · 衬线字(serif)。
- dark/light 开关 = 两种气质切换；active/hover 用**彩色描边**而非彩色填充。
- 已落地：`desktop/src/styles.css`(chrome) + `desktop/src/copilot-theme.css`(CopilotChat 对齐)。
- **不**采 Cherry 的 neutral-first / "iA Writer 味"。

## 2. 布局 / IA（Palot + Codex + Cherry 综合）

```
┌ TopBar(44px): ☰  brand  当前会话 ···············  ⚙️  ⌘K ┐
├─────────┬───────────────────────────┬───────────────────┤
│ 会话列表  │  对话(CopilotChat)          │  数据/产物面板        │
│ (220px) │   composer: + / @ /command  │  卡片网格           │
│ 可收起    │   富工具渲染 · sub-agent 卡  │  点卡→全窗 overlay   │
│         │   内联权限 · 交互提问         │  (md/plot/表/图/geo) │
└─────────┴───────────────────────────┴───────────────────┘
⚙️ 设置（抽屉/独立窗）: 主题 · 模型 · 能力/plugin · MCP · 知识库(未来)
⌘K 命令面板(cmdk): 搜会话/切换/跑命令
```
- 左/右**可收起**（已有）；列宽按 Cherry：侧栏 220px。
- 顶栏 44px（Cherry `--app-top-chrome-height`）。

## 3. 对话模块（Palot 拆法 + goose 的 HITL）

镜像 `palot/.../components/chat/` 的拆分：
- **composer**：输入框 + `+`(组织 workspace，已用 toolsMenu) + `@`文件提及 + `/`命令 + skill 选择器 + 附件拖拽。
- **富工具渲染**：每个 tool call 卡片化（`tool-card`）——文件读取带行号/高亮(Shiki)、编辑 inline diff、bash ANSI、搜索结果、任务清单进度。
- **sub-agent 卡**：委派/swarm 任务的活动卡，可折叠子会话（**接我们已有的 swarm 后端**）。
- **内联权限**：approve/deny + allow once/always（接 ApprovalGate）。
- **交互提问**：radio/checkbox/文本（goose 的 `ElicitationRequest`；AG-UI HITL）。

## 4. 数据/产物面板（Codex 的卡片→overlay，你点名要的）

- 右栏 = **产物卡网格**（每产物一卡：简报 md / 图表 / shapefile 地图 / 数据表 / tool 输出）。
- **点卡 → 全窗 overlay 放大占满**（不是只撑右栏）：overlay 里类型化渲染 + 关闭(Esc)；进一步可 Tauri **弹独立窗口**（Codex pop-out）。
- 后续：diff/review 面板 + 行内评论→注入输入（Palot/Codex）。

## 5. 设置（⚙️，已有骨架，按 Cherry 两栏细化）

主题(dark/light) · 模型 · 能力/plugin 开关 · MCP 增删 · （未来）知识库。两栏：左 200px 菜单 + 右详情（Cherry 的 settings 布局）。

## 6. 状态架构（Palot 的 Jotai 切片，规模化时上）

`atoms/`: chat / messages / streaming / sessions / connection / ui / preferences …。现阶段 React state 够用；面板/会话多起来再迁 Jotai。

## 7. 生态协议判断（你的 Q3：是否还需要）

| 层 | 协议 | 我们 | 判断 |
|---|---|---|---|
| 传输(agent↔UI) | **AG-UI** | ✅ 在用 | **够，留着**。事实标准、跨框架/语言。 |
| 工具/数据生态 | **MCP** | ✅ 适配器 | **够，留着**。 |
| 生成式 UI 载荷 | **A2UI**(声明式 UI) / **MCP-UI·MCP-Apps**(资源式 UI) | ❌ 没用，手写 renderer | **现在不需要**（见下） |

**判断：现在不引入生成式 UI 协议（A2UI / MCP-UI）。** 理由：
- 我们的可视化是**已知类型**（md / plotly / 地图 / 表）——手写 tool renderer 简单、可控、够用。
- A2UI（CopilotKit 内建）/ MCP-UI（goose 用）的价值在 **agent 即兴拼任意未知 UI**——我们没这需求；basicCatalog 也不含 plotly/地图，自定义 catalog 等于又手写一遍。
- **触发再上**：当 (a) plugin 生态要让第三方 agent 注入自定义 UI，或 (b) 需要跨端(移动/原生)渲染时——A2UI 是首选（与 AG-UI 互补、CopilotKit 已内建）。届时按 `copilotkit-generative-ui` 的例子接。

> 一句话：**AG-UI + MCP 两条标准够用；生成式 UI 协议(A2UI/MCP-UI)留作触发式升级，不现在做。**

## 8. 各参考博采清单（attribution）

| 参考 | 我们拿什么 |
|---|---|
| **cherry-studio** | **只取工程做法**：shadcn/ui + Tailwind + 语义 token 的组织方式、组件变体、图标层级铁律、两栏设置、220px 侧栏。**其中性极简的视觉调性不取**（用户不喜欢，美术调性另定） |
| **palot** | 架构拆分：chat/ 子组件、review 面板、Jotai 切片、slot 化可收侧栏；composer 全套(@//skill) |
| **codex** | 右面板卡片→**全窗 overlay**、pop-out 独立窗、diff 折叠 |
| **goose** | 内联权限、交互提问(Elicitation)、（MCP-UI 作 A2UI 之外的备选认知） |
| **ag-ui / generative-ui** | 协议事件词汇补全(STATE/MESSAGES snapshot…)、A2UI/MCP-Apps 接法（触发时） |

## 9. 建议构建顺序

1. **视觉根基**：Tailwind v4 + shadcn/ui + 语义 token（§1）——一次性拉观感。
2. **数据面板卡片→overlay**（§4，你点名）。
3. **composer 全套**（@ / / / skill）+ **富工具渲染**(tool-card + Shiki)（§3）。
4. **sub-agent 卡 + 内联权限/提问**（§3，接 swarm + ApprovalGate）。
5. 命令面板 ⌘K、设置两栏细化、Jotai（规模化时）。

生成式 UI 协议：**暂不做**（§7），留触发式升级。
