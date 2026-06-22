# 实现现状（as-built）

本文是**改代码的人的地图**：代码分层、模块清单、各子系统落在哪个文件、CLI 入口、依赖、测试、已知技术债。设计依据见 [`architecture.md`](architecture.md)，平台契约见 [`platform.md`](platform.md)——本文不重述，只指路。

最近更新：2026-06-22。

---

## 1. 代码分层（不变量 8 的落点）

四层，依赖只向下，deepagents/langgraph/mirage/docling **只在 `infra/`**：

```
cli.py                      入口：info/chat/research/repl/serve/write/brief/swarm/sessions
  │
session/build.py            装配 → 返回 SessionEngine Protocol（业务侧只认抽象）
  │
core/                       纯 Pydantic 契约，零 infra 依赖
  ├ unit.py                 UnitManifest / UnitRegistry / SessionSpec（platform.md §2-3）
  ├ workflow.py             遗留 manifest 前身（迁移残留，逐步退役）
  ├ task.py / state.py      TaskSpec / 会话状态
  ├ judgment.py             JudgmentItem（判断队列条目，稳定 crc32 id）
  └ index.py                IndexEntry（题录/节点）
  │
infra/                      唯一可 import deepagents/langgraph/mirage/docling
  │  （藏在 SessionEngine Protocol 之后，见 infra/session.py）
  │
workflows/                  驱动器（编排，调 infra）
skills/ + prompts/          policy（SKILL.md）与提示词，外置
server/                     引擎 API（FastAPI REST+WS 包 SessionEngine）
desktop/                    Tauri 壳 + 前端（开发中）
```

`SessionEngine` Protocol 定义在 `infra/session.py`（本文件**不** import deepagents）——隔离边界的代码落点。切换底层（含整体换掉 deepagents、退回裸 LangGraph）不动 core 与业务。

## 2. infra/ 模块清单

| 模块 | 职责 | 状态 |
|---|---|---|
| `deepagents_engine.py` | `DeepAgentsSession`（SessionEngine 实现）：装 Mirage backend + create_deep_agent + 中间件（软中断 + 人审闸）+ SqliteSaver | 核心 |
| `mirage_backend.py` | `StudioBackend`：Mirage VFS backend，补 ls/als、常驻事件循环（解 asyncpg 跨循环）、`allow_exec` 闸 | 核心 |
| `session.py` | `SessionEngine` Protocol + `SessionEvent`（turn_start/text_delta/tool_*/agent_end/error/permission_request） | 隔离边界 |
| `session_registry.py` | `.session.json` 读写 + 列举（list/resume） | 有 |
| `llm.py` | `provider:model` 解析（anthropic/deepseek/openai） | 有 |
| `web.py` | Jina/Tavily 搜索+抓取，开关 | 有 |
| `resources.py` / `db_tools.py` | 多库挂 `/db/<alias>` + `run_sql`/`list_databases`（只读池、纵深护栏） | 有 |
| `corpus/` | 三粒度检索：`embed.py`(bge-m3+MMR)、`loader.py`、`tools.py`(semantic/keyword/read_doc) | 有 |
| `research/` | grounded-write 研究内核：`loop.py`(研究子环)、`fanout.py`(递归多 agent map-reduce)、`md_corpus.py`、`state.py`、`search.py`、`verify.py` | 有（已验证） |
| `writing/` | `compose.py`(写作微环 + number_check)、`artifacts.py`(figures/tables 确定性渲染) | 有 |
| `data/` | `metric_store.py`(安全 DB 取数中介)、`providers.py`(EvidenceProvider) | 有 |
| `approval.py` | 工具人审闸：`ApprovalGate` + `HumanApprovalMiddleware.wrap_tool_call` | 本会话新增 |
| `soft_interrupt.py` | 软中断：`Inbox` + `SoftInterruptMiddleware.before_model`（注入点 D） | 本会话新增 |
| `swarm/` | 动态多 agent（见 [`multi-agent.md`](multi-agent.md)）：registry/runtime/plan/conflict/worktree | 本会话新增 |
| `providers/catalog.py` | 模型目录：model→{tier,auth_env,ctx}，按角色路由 | 本会话新增 |

## 3. 子系统详解（去哪个文件改）

### 3.1 会话引擎
`deepagents_engine.py::DeepAgentsSession` —— 每 session 一个 Mirage Workspace（隔离 VFS）→ `StudioBackend` → `create_deep_agent(middleware=[软中断, 人审闸], checkpointer=SqliteSaver)`。`prompt()` 用同步 `.stream()` 产 `SessionEvent`（Mirage fs 是 asyncio.run 同步包装，不能用 ainvoke）。`allow_exec=False` 在 backend 层禁 deepagents 的 execute 工具（防经子进程读 env/DSN 绕过安全中介）。

### 3.2 三粒度检索 + 递归 fanout
检索三分（不是 vectorless vs vector 二分）：`semantic_search`（bge-m3 文档/节点级 Hop-0 召回，跨中英）、`keyword_search`（FTS）、`read_doc`（整篇/节，push-pull——search 只返 snippet，强制后续 read 拿全文）。**不切块、不从片段作答**。

递归 fanout（`research/fanout.py`，「大量 research」的核心）：planner 决定 → 可拆且未到 max_depth 则 fan-out 子节点（可再 fanout）；否则作叶子跑研究子环。六要件：语料感知 + MMR 发散 planning（防 scope 塌向中心）、广度均分预算、Semaphore 并行限流、确定性 merge（按 node_id 去重）、bridge 提档（≥2 scope 命中升一档）、落盘 `evidence/`。实测 2568 篇 → 15–18 并行 agent / 66–80s。**封顶变量**：max_depth/max_width/max_leaves/concurrency。

### 3.3 DB 双通道 + 安全取数
两条路，按场景选：
- **Mirage run_sql**（会**给 agent SQL**）：`db_tools.py`，只读池 + 单语句 + 自动 LIMIT + statement_timeout。看结构走 VFS 文件视图，计算走 `run_sql`。
- **MetricStore 安全中介**（agent **不见 SQL**）：`data/metric_store.py`，只读 + indicator/region 白名单 + 表名写死 + 参数占位符；只暴露 `series`/`by_region` 等具名原语；`as_evidence()` 产证据行。grounded-write 的 data preset 用这条。**每个新能力的安全中介要逐能力手建**（MetricStore 模式可照搬，无法自动生成）。

### 3.4 grounded-write 内核
- **研究子环** `research/loop.py`：WorkingMemory（pool + curated + doc_store 两层记忆）+ curate（上限+重要性标签+减法淘汰）+ verify（保真工具）+ 抗卡护栏。
- **写作微环** `writing/compose.py`：compose → measure → expand → cite_check + **number_check**（确定性数字护栏：抽正文载荷数字，逐个核对必须出现在本节证据，否则 L5 入队；零 LLM、100% 覆盖）+ in-loop verify + **确定性自纠环**（违例先定向修复→复检，修不好才升队列）。
- **figures/tables** `writing/artifacts.py`：图表不经 LLM，renderer 从查询结果直出（表=markdown，图=matplotlib+seaborn PNG）；`[[图]]`/`[[表]]` CJK 占位 + 装配时按全文顺序编号。
- **判断队列** `core/judgment.py`：按杠杆排序（矛盾 L5 > 未核实 L4 > 缺口 L3）；落 `judgment_queue.json`，`revise` 回边消费。

### 3.5 软中断 + 工具人审闸（本会话新增）
- `soft_interrupt.py`：每会话 `Inbox`，`SoftInterruptMiddleware.before_model` 在安全点 D（工具结果后、下次模型调用前）drain 队列 → 合并成一条 user message 追加。一管三用：agent 间通信 / 判断队列注入 / 用户中途插话。守 tool_use/tool_result 配对。
- `approval.py`：`HumanApprovalMiddleware.wrap_tool_call`——工具执行前过 `ApprovalGate`（gated_tools，`"*"`=审一切），放行→handler、拒绝→error ToolMessage。常驻默认透明。

### 3.6 动态多 agent swarm（本会话新增）
`infra/swarm/`——与确定性 fanout 并存、不替代（fanout 是 swarm 可调的有界工具）。详见 [`multi-agent.md`](multi-agent.md)。文件：`registry.py`（深度封顶 spawn 树 + DM/broadcast）、`runtime.py`（SwarmRuntime spawn-and-run + 完成报告回父）、`plan.py`（VersionedPlan，coordinator 单写）、`conflict.py`（无锁 file-touch 检测）、`worktree.py`（worktree-per-scope 隔离/集成）。

### 3.7 引擎 API + 桌面
- `server/app.py`：FastAPI 把 SessionEngine 经 REST（health/capabilities/sessions/files）+ WebSocket（流式回合，预留 permission 往返）暴露。引擎进程内同步 → 每回合在**工作线程**跑、经线程安全队列转回 WS（绝不在事件循环里直接驱动）。
- `desktop/`：Tauri v2 壳（Rust spawn/监督 Python sidecar）+ vanilla-TS 前端。打包见 [`packaging.md`](packaging.md)。

## 4. CLI 入口（cli.py）
| 命令 | 干什么 |
|---|---|
| `info` | 版本 + 核心契约冒烟 |
| `chat` | 起隔离会话发一条消息（debug 入口） |
| `research` | DeepResearch（两阶段、文件化、带引用） |
| `repl` | 本地交互式多轮对话（codex 式常驻会话、流式、续跑） |
| `serve` | 起引擎 API（REST+WS，供桌面壳/任意前端） |
| `write` | 通用 runtime 对话单发（`/能力 @plugin` 约定，--session 续跑） |
| `brief` | grounded-write 一次性驱动（plugin + scope JSON） |
| `swarm` | 动态多 agent（coordinator 可 spawn 子 agent 协作） |
| `sessions` | 列举持久会话 |

## 5. 依赖（pyproject extras）
`core` 默认轻（pydantic/typer/rich/yaml）。重依赖按 extra 隔离（隔离纪律的工程化）：
`agent`（deepagents/langchain）· `vfs`（mirage-ai）· `pg`（asyncpg/psycopg）· `doc`（docling）· `viz`（matplotlib/seaborn）· `embed`（sentence-transformers/torch，bge-m3 GPU）· `desktop`（fastapi/uvicorn/websockets/python-multipart）· `package`（pyinstaller）· `dev`（pytest/ruff/mypy）。

本机 torch 走 cu128 源（pyproject `[[tool.uv.index]]`）。

## 6. 测试
`tests/`（pytest，约 80 例全过，零网络）：number_check、装配重编号、稳定 id、scope 校验/绑定/门控、plugin lint、配置标识符防线、run_brief 编排（假 provider+假模型）、工具人审闸、软中断注入、swarm（registry/spawn/plan/冲突/恢复）、真临时 git repo 的 worktree、模型目录。

端到端实测（真库+deepseek，`scripts/experiments/`）：四川耕地简报（13 节/DB 证据/数字 grounded/护栏拦截）、研究 fanout（2568 篇/15–18 并行）、保真探针（60/60）、节点级检索（R@5 0.93）、live swarm（coordinator spawn→子跑→报告回）。

## 7. 已知边界 / 技术债（诚实记录）
- **Mirage monkeypatch `open`** 是聪明但脆的 hack——已害出 `python open('/db/..')` 子进程 bug；并发桌面/swarm 场景风险最高。
- **同步引擎 + 内部 asyncio.run**——逼得 server WS、swarm、研究 fanout 都开工作线程绕；限制并发模型上限。
- **deepagents churn 税**——pin `>=0.6.7,<0.7`（0.7 删 `ls_info`）；是栈里最易逼返工的一块。
- **每个新能力的安全中介手建**（§3.3）。
- **`core/workflow.py`** 遗留 manifest 前身与 `UnitRegistry` 并存，逐步退役。
- **核心赌注未验**（`architecture.md` §6）——draft-first/判断队列 的证伪实验至今没跑。
- **swarm 涌现行为未端到端验**——机制单测充分，但「模型自己决定 spawn 做多 agent 协作」的完整 demo 没跑（flaky、烧 token）。
- **target 接线**（platform.md §10）：guarded/scripted enforcement、build(SessionSpec) 全装配、分层记忆接口、swarm→server REST。
