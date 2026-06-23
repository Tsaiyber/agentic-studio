# 桌面 UI 规划（Agentic Studio Desktop）

> 本文是 UI 的**设计/构建规划**——已定决策、待定项、构建阶段。与 as-built 分工见
> [platform](platform.md)（机制）/[architecture](architecture.md)（依据）。几何可视化的 GeoLibre
> 插件化方向见 §9 延后项。每条决策在 §11 留痕。

---

## 0. 现状（已实现，commit 截至 1322d06）

- **后端 AG-UI**：`POST /agui`（SSE，content-type 随 `Accept` 协商）已通；CopilotChat 经自管
  `HttpAgent` 直连。
- **后端 REST**：`/health` `/capabilities` `/skills` `/sessions`(CRUD) `/sessions/{sid}/{files,raw,history,resources}`（resources=GET/POST/DELETE 资源热加载）`/swarm`。
- **前端**：React + CopilotKit v2 三栏壳。左=资源+功能单位列表（**将重排为会话列表**）、中=CopilotChat、
  右=文件树+预览（**将升级为类型化数据面板**）。
- **栈**：Tauri v2 + React + TS + Python(FastAPI) sidecar；CopilotKit v2 + `@ag-ui/client`；引擎 deepagents/LangGraph。

## 1. 信息架构（确定）

```
┌─ TopBar: brand · 当前会话名 ······························· ⚙️设置 ─┐
├──────────┬───────────────────────────┬──────────────────────────┤
│ 会话列表   │  对话                       │  数据面板（产物 / 数据）     │
│ /sessions │  ┌ ChatHeader: 标题 ·「+」组织workspace ┐            │
│ ＋新建     │  │ CopilotChat(threadId=活动会话)        │  类型化查看器:    │
│ ·选中=激活 │  │ + renderToolCalls 内联渲染器          │  md/地图/图/表    │
│           │  └────────────────────────────────────┘  ↑文件树点选驱动 │
└──────────┴───────────────────────────┴──────────────────────────┘
⚙️设置抽屉: dark/light 主题 · 模型 · 能力/plugin 开关 · MCP 管理
```

| 区域 | 职责 | 数据源 |
|---|---|---|
| TopBar | 品牌 · 当前会话 · ⚙️ 入口 | — |
| 左·会话列表 | 列出/新建/改名/删/选中会话；选中 = 设 `activeSessionId` | `/sessions` |
| 中·对话 | CopilotChat（流式 + 工具内联渲染）；ChatHeader 的「+」=组织 workspace | `/agui` + `/resources` |
| 右·数据面板 | 会话 workspace 文件/产物树 → 按类型打开查看器 | `/files` `/raw` `/geojson` |
| ⚙️ 设置 | 主题 / 模型 / 能力 plugin 开关 / MCP | `/skills` `/capabilities` 新端点 |

## 2. 组件树 + 状态归属（确定）

```
App  (state: activeSessionId, theme, settingsOpen)
├─ TopBar(brand, ⚙️)
├─ SessionList(左)                 → setActiveSessionId；/sessions CRUD
├─ ChatPane(中)
│   ├─ ChatHeader(标题,「+」→ Resources 弹层)
│   └─ CopilotKitProvider(agentId, renderToolCalls=[plot,map,table])
│         └─ CopilotChat(threadId=activeSessionId)
├─ DataPanel(右)                   → 文件树 + 类型化查看器（共享组件）
└─ SettingsDrawer(⚙️)             → ThemeToggle / Model / Capabilities / MCP
```

- **`activeSessionId` 提到 App**：左列表设它，中（threadId）、右（sessionId）、「+」资源都用它 → 三栏同一会话。
- **共享查看器组件** `MarkdownView / MapView / PlotView / TableView / ImageView`：右面板按文件类型用，
  对话内联（工具渲染器）也用——同一套，不重复实现。

## 3. 数据可视化体系（确定）

| 类型 | 右面板（持久产物） | 对话内联（生成式） | 库 |
|---|---|---|---|
| markdown | `.md` → 渲染 | 助手文本默认 md | react-markdown |
| 地理 | `.shp`/`.geojson` → 地图 | `show_map` 工具 | MapLibre GL（见 §5） |
| plotly 图 | plotly spec `.json` | **`plot` 工具内联出图** | react-plotly.js |
| 数据表 | `.csv` / DB 结果 | `show_table` 工具 | TanStack Table |
| 图片 | `.png` | — | `<img>` |

## 4. 对话内联生成式 UI（确定）

- **机制**：`CopilotKitProvider` 的 `renderToolCalls=[…]` 注册工具渲染器（这也是选 CopilotChat 而非
  headless 的原因——headless 要自写全部消息/工具渲染）。
- **契约**：后端能力暴露工具 `plot(figure)` / `show_map(path)` / `show_table(...)`；agent 调用 → 工具
  调用/结果带 spec → 前端对应渲染器在对话气泡里出图。与 §3 右面板查看器**共用组件**。

## 5. 几何可视化（确定近期路线；GeoLibre 插件化见 §9）

- **关键事实**：GeoLibre（opengeos）是 **宿主应用**（Tauri+React+FastAPI，几乎同我们的栈），引擎**底层即
  MapLibre GL JS**，**不可作为组件嵌入**（无 npm 组件，靠插件扩展）。故近期"GeoLibre 那种效果" = 用其引擎。
- **引擎**：MapLibre GL JS，React 包装 `react-map-gl/maplibre`。**二维**。
- **底图**：**天地图 WMTS**（`vec_w` 矢量 + `cva_w` 注记，EPSG:3857）。**需天地图 token（tk）**——当密钥/配置注入，不硬编码。无 token 时退化为占位 XYZ 底图。
- **数据**：`GET /sessions/{sid}/geojson?path=x.shp` → pyogrio + shapely → GeoJSON，**pyproj 重投影到
  EPSG:4326**（源 CRS 读 `.prj`）。
- **新增依赖**：前端 `react-map-gl` `maplibre-gl`；后端 `pyproj`。

## 6. ⚙️ 设置（确定）

- **dark/light 主题**：`<html data-theme>` + CSS 变量 + `localStorage`（即时切换）。
- **模型**：下拉 → 切换（触发会话重建 / mgr.open 按 model 变更重建）。
- **plugin / 能力**：`/skills` 列出 + 开关（激活集 → reconfigure / `POST /capabilities`）。
- **MCP 管理**：列出 / 新增（stdio 本地命令 或远程 url）/ 删除 → 挂为会话能力（复用 `infra/mcp_adapter`，
  reconfigure）。

## 7. 后端端点（现有 + 新增）

**现有全保留**：`/health` `/capabilities` `/skills` `/sessions`(CRUD) `/files` `/raw` `/history`
`/resources`(GET/POST/DELETE) `/agui` `/swarm`。

**新增**：
| 端点 | 用途 | 阶段 |
|---|---|---|
| `GET /sessions/{sid}/geojson?path=` | shapefile→GeoJSON（pyproj→4326）供地图 | C |
| `POST /sessions/{sid}/capabilities {capabilities}` | 能力/plugin 开关 → reconfigure | B |
| 模型切换（PATCH 或 reconfigure 入参） | 换模型 → 重建 | B |
| `GET/POST/DELETE /sessions/{sid}/mcp` | MCP 服务器增删查 → 挂能力 | B |
| `plot` / `show_*` 工具（后端能力） | 内联生成式可视化 | D |

## 8. 构建阶段（每阶段：编译验证 + 用户浏览器验）

- **A** 壳 + dark/light 主题 + 会话列表（/sessions）+ 设置抽屉骨架（主题/模型/能力列表）。
- **B** 设置做实：能力开关（`POST /capabilities`）+ 模型切换 + **MCP 增删端点 + UI**。
- **C** 数据面板类型化：markdown 渲染 + **地图（MapLibre+天地图）+ `/geojson`** + 数据表。
- **D** **plotly 内联**（`plot` 工具 + react-plotly 渲染器）+ ChatHeader「+」组织 workspace。

> 顺序可调：若优先看可视化，可 A → C → D → B。

## 9. 延后项（明确记录，后面再做）

- **GeoLibre 插件化（用户明确要做、后面再谈）**：希望用 **GeoLibre 的可视化 + 计算库**。候选——
  (b) 把我们的 agent 做成 **GeoLibre 插件**（GeoLibre 当宿主）；或嵌入/并行用 GeoLibre 干重型 GIS。
  长期可能比自建 GIS 更省（不重复造）。**触发时机**：当地理/计算成为重心。
- **天地图 token** 待用户提供；**长江遗产 .shp 的源 CRS** 待确认（读 `.prj` 自动）。
- **CopilotChat 的 composer 能否塞「+」** 待验；不行则放 ChatHeader 旁（紧邻输入框）。
- MapLibre **离线底图退化**策略。

## 10. 现有代码重排（不白做）

- `LeftPanel`（资源 + skills）→ 拆：**SessionList**(左) + **Resources**(→ ChatHeader「+」弹层) + skills(→ ⚙️ 设置)。
- `RightPanel`（文件树 + `<pre>`/img）→ **DataPanel**（类型化查看器：Markdown/Map/Plot/Table/Image）。
- `App` → 新壳 + `activeSessionId`/`theme` 状态。
- 后端端点全保留，加 §7 新增。

## 11. 决策记录（confirmed）

| # | 决策 | 选择 |
|---|---|---|
| 1 | 整体布局 | **Chat 中心**（左会话 · 中对话 · 右数据面板 · ⚙️设置） |
| 2 | 对话框实现 | **CopilotChat + 工具渲染器**（非 headless）——为内联 plotly/地图/md |
| 3 | 会话列表数据源 | **我们的 `/sessions`**（会话=workspace） |
| 4 | 几何引擎 | **MapLibre GL + 天地图**（= GeoLibre 引擎；GeoLibre 本身不可嵌入） |
| 5 | 底图 / 维度 | **天地图 WMTS · 二维** |
| 6 | 设置内容 | 主题(dark/light) · 模型 · 能力/plugin 开关 · MCP |
| 7 | GeoLibre 插件化 | **延后**（§9）——用其可视化 + 计算库，时机成熟再做 |

## 12. 实现状态

按 `/goal @docs/ui-plan.md 全部做完，除了地图` 实现：

- ✅ **Phase A**（IA 重排 + dark/light 主题）：TopBar · SessionList(/sessions) · ChatPane(CopilotChat,
  ChatHeader「+」组织 workspace) · DataPanel · SettingsDrawer · theme.ts。
- ✅ **Phase B**（设置做实）：能力/plugin 开关、模型切换、MCP 增删——SessionManager 中心化重建
  （`set_config`/`set_mcp`/`_registry_for`）+ 端点 `GET/PATCH /config`、`GET/POST/DELETE /mcp`。
- ✅ **Phase C（除地图）**：DataPanel 类型化查看器——markdown(react-markdown)、CSV 表、png 图、
  .json(Plotly 规格→图)。
- ✅ **Phase D**（plotly 内联）：后端 `plotting` 能力（`plot(figure)`）+ 引擎累积 tool args + `/agui`
  发 `TOOL_CALL_ARGS` + 前端 `defineToolCallRenderer` 内联渲染 Plotly。
- ⏭️ **地图（§5 libregeo/MapLibre/天地图/`/geojson`）**：按目标**跳过**，待 GeoLibre 插件化（§9）一并定。

验证：153 测过、ruff 净、前端 tsc + vite build 过。浏览器侧渲染/交互需 `npm run dev` 实看（本机无浏览器）。
