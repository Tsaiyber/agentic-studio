# 实现现状（as-built）

本文是供修改代码者使用的实现索引：代码分层、模块清单、各子系统的实现位置、CLI 入口、依赖、测试、已知限制。设计依据见 [architecture.md](architecture.md)，平台契约见 [platform.md](platform.md)；本文不重述设计，仅指明实现位置。

最近更新：2026-06-22。

---

## 1. 代码分层

四层结构，依赖只向下，deepagents / langgraph / mirage / docling 仅存在于 `infra/`（对应不变量 8）：

```
cli.py                      入口：info/chat/research/repl/serve/write/brief/swarm/sessions
  │
session/build.py            装配，返回 SessionEngine Protocol（业务层仅依赖抽象）
  │
core/                       纯 Pydantic 契约，零 infra 依赖
  ├ unit.py                 UnitManifest / UnitRegistry / SessionSpec（platform.md §2-3）
  ├ task.py / state.py      TaskSpec / ResearchBrief（deepresearch 输入）/ 会话状态
  ├ judgment.py             JudgmentItem（判断队列条目，稳定 crc32 id）
  ├ index.py                IndexEntry（题录与节点）
  └ trajectory.py           TrajectoryStep / TrajectoryRecord（决策轨迹契约，roadmap E1）
  │
infra/                      唯一可 import deepagents / langgraph / mirage / docling 的层
  │  （隐藏在 SessionEngine Protocol 之后，见 infra/session.py）
  │
workflows/                  驱动器（编排，调用 infra）
eval/                       证伪/评测度量层（metrics + experiment，仅依赖 core，roadmap E3）
skills/ + prompts/          policy（SKILL.md）与提示词，外置
server/                     引擎 API（FastAPI REST + WebSocket，包装 SessionEngine）
desktop/                    Tauri 外壳与前端（开发中）
```

`SessionEngine` Protocol 定义于 `infra/session.py`（该文件不 import deepagents），是隔离边界的代码落点。切换底层实现（包括整体替换 deepagents、退回裸 LangGraph）不影响 core 与业务层。

## 2. infra 模块清单

| 模块 | 职责 | 状态 |
|---|---|---|
| `deepagents_engine.py` | `DeepAgentsSession`（SessionEngine 实现）：装配 Mirage backend、`create_deep_agent`、中间件（软中断与人审闸）、SqliteSaver | 核心 |
| `mirage_backend.py` | `StudioBackend`：Mirage VFS backend，补充 ls / als，常驻事件循环（解决 asyncpg 跨循环问题），`allow_exec` 闸 | 核心 |
| `session.py` | `SessionEngine` Protocol 与 `SessionEvent`（turn_start / text_delta / tool_* / agent_end / error / permission_request） | 隔离边界 |
| `session_registry.py` | `.session.json` 读写与列举（list / resume） | 已实现 |
| `llm.py` | `provider:model` 解析（anthropic / deepseek / openai） | 已实现 |
| `web.py` | Jina / Tavily 搜索与抓取，开关控制 | 已实现 |
| `resources.py` / `db_tools.py` | 多库挂载 `/db/<alias>` 与 `run_sql` / `list_databases`（只读池，纵深护栏） | 已实现 |
| `corpus/` | 三粒度检索：`embed.py`（bge-m3 与 MMR）、`loader.py`、`tools.py`（semantic / keyword / read_doc） | 已实现 |
| `blocks.py` | **building-block 能力**：把研究子环 / 递归fanout / 写作微环 / number_check 登记为一等可复用编排原语（`agent_facing=False`），`resolve_blocks(registry)` 解析成 `BuildingBlocks` 注入 workflow 骨架（见 [refactor-capability-decomposition.md](refactor-capability-decomposition.md)） | 本次新增 |
| `research/` | 研究原语实现：`loop.py`（研究子环）、`fanout.py`（递归多 agent map-reduce）、`md_corpus.py`、`state.py`、`search.py`、`verify.py`（经 `blocks.py` 登记为 building-block） | 已实现并验证 |
| `writing/` | 写作原语实现：`compose.py`（写作微环与 number_check）、`artifacts.py`（figures / tables 确定性渲染）（经 `blocks.py` 登记为 building-block） | 已实现 |
| `data/` | `metric_store.py`（安全 DB 取数中介）、`providers.py`（EvidenceProvider） | 已实现 |
| `approval.py` | 工具人审闸：`ApprovalGate` 与 `HumanApprovalMiddleware.wrap_tool_call` | 本次新增 |
| `soft_interrupt.py` | 软中断：`Inbox` 与 `SoftInterruptMiddleware.before_model`（注入点 D） | 本次新增 |
| `context_offload.py` | **上下文工程中间件**（harness runtime 前沿）：`ToolResultOffload.wrap_tool_call` 把超阈值工具结果**入历史前**全文落 `tool_outputs/`，上下文只留预览 + `read_file` 指针（workspace-as-state 推论；provider 无关、确定性、不丢真值；守 tool_use/tool_result 配对）。与 deepagents 默认 `SummarizationMiddleware` 互补——它管单条结果体量、摘要器管历史整体 | 本次新增 |
| `compute.py` | **受控计算 sandbox**（数据计算骨架 B1，权限围栏第3道）：`ComputeSandbox.run` 擦净子进程 env（剥离 DSN/密钥，`scrub_env`）+ 限定 `compute/inputs`(读)/`compute/outputs`(写) + 产溯源清单 `manifest.json`（输入/代码/结果 sha256，计算 grounding）。区别于 `python-exec`（能读 .env）。见 [data-compute-skeleton.md](data-compute-skeleton.md) | 本次新增（P0） |
| `swarm/` | 动态多 agent（见 [multi-agent.md](multi-agent.md)）：registry / runtime / plan / conflict / worktree | 本次新增 |
| `providers/catalog.py` | 模型目录：model 到 {tier, auth_env, ctx} 的映射，按角色路由 | 本次新增 |
| `trajectory.py` | 决策轨迹记录器：消费 SessionEvent 聚合落 JSONL（roadmap E1，接入 `DeepAgentsSession.prompt` 旁路） | 本次新增 |
| `memory.py` | 分层记忆门面 `Memory`：工作(VFS)/短期(history_fn)/长期(searcher) 统一读写（roadmap F2） | 本次新增 |
| `mcp_adapter.py` | MCP-backed capability 适配层：把 MCP tools_provider 包装成 capability 挂入注册表；`register_mcp_stdio` 注册 stdio server（roadmap D1） | 本次新增 |
| `mcp_client.py` | 最小**同步** MCP stdio 客户端（JSON-RPC 握手/tools.list/tools.call）+ `mcp_stdio_tools` 包装 langchain 工具（roadmap D1 live；避 async/#8 冲突） | 本次新增 |

## 3. 子系统实现位置

### 3.1 会话引擎

`deepagents_engine.py::DeepAgentsSession`：每个 session 对应一个 Mirage Workspace（隔离 VFS），经 `StudioBackend` 接入 `create_deep_agent(middleware=[软中断, 人审闸], checkpointer=SqliteSaver)`。`prompt()` 使用同步 `.stream()` 产生 `SessionEvent`（Mirage 文件系统方法为 `asyncio.run` 同步包装，不可使用 `ainvoke`）。`allow_exec=False` 在 backend 层禁用 deepagents 的 execute 工具，以防经子进程读取 env 或 DSN、绕过安全中介。

### 3.2 三粒度检索与递归 fanout

检索分三种粒度（非 vectorless 与 vector 的二分）：`semantic_search`（bge-m3 文档级或节点级 Hop-0 召回，支持中英跨语言）、`keyword_search`（全文检索）、`read_doc`（整篇或节，采用 push-pull——search 仅返回 snippet，强制后续 read 获取全文）。不切块、不从片段作答。

递归 fanout 位于 `research/fanout.py`，为大规模研究的核心机制：planner 决策，若可拆分且未达 `max_depth` 则 fan-out 子节点（子节点可再 fanout），否则作为叶子运行研究子环。六项要件：语料感知加 MMR 发散 planning（防止 scope 向中心塌缩）、广度均分预算、Semaphore 并行限流、确定性 merge（按 node_id 去重）、bridge 提档（被两个及以上 scope 命中的节点提升一档）、产物落盘至 `evidence/`。实测在 2568 篇语料上产生 15–18 个并行 agent，墙钟 66–80 秒。封顶变量：max_depth / max_width / max_leaves / concurrency。

### 3.3 DB 双通道与安全取数

两条通道，按场景选择：

- **Mirage run_sql**（向 agent 暴露 SQL）：`db_tools.py`，只读池、单语句、自动 LIMIT、statement_timeout。查看结构走 VFS 文件视图，计算走 `run_sql`。
- **MetricStore 安全中介**（agent 不接触 SQL）：`data/metric_store.py`，只读、indicator 与 region 白名单、表名写死、参数占位符；仅暴露 `series`、`by_region` 等具名原语；`as_evidence()` 产生证据行。grounded-write 的 data preset 使用此通道。每个新能力的安全中介需逐能力构建（MetricStore 模式可复用，但无法自动生成）。

### 3.4 grounded-write 内核

- **研究子环**（`research/loop.py`）：WorkingMemory（pool、curated、doc_store 两层记忆），curate（带上限、重要性标签与减法淘汰），verify（保真工具），抗卡护栏。
- **写作微环**（`writing/compose.py`）：compose、measure、expand、cite_check，加 number_check（确定性数字护栏：抽取正文中的载荷性数字，逐个核对必须出现在本节证据中，否则以 L5 入队；零 LLM 成本、100% 覆盖），加 in-loop verify，加确定性自纠环（违例时先定向修复并复检，修复失败方升入队列）。
- **figures / tables**（`writing/artifacts.py`）：图表不经 LLM，由 renderer 从查询结果直接渲染（表为 markdown 直出，图为 matplotlib 加 seaborn 输出 PNG）；`[[图]]` 与 `[[表]]` 为 CJK 占位符，装配时按全文顺序编号。
- **判断队列**（`core/judgment.py`）：按杠杆排序（矛盾 L5 > 未核实 L4 > 缺口 L3）；落于 `judgment_queue.json`，由 `revise` 回边消费。

### 3.5 软中断与工具人审闸（本次新增）

- `soft_interrupt.py`：每会话一个 `Inbox`，`SoftInterruptMiddleware.before_model` 在注入点 D（工具结果之后、下次模型调用之前）排空队列，合并为一条 user message 追加。同一机制服务三类用途：agent 间通信、判断队列注入、用户中途插话。遵守 tool_use 与 tool_result 的配对约束。
- `approval.py`：`HumanApprovalMiddleware.wrap_tool_call` 在工具执行前经 `ApprovalGate` 判定（`gated_tools`，`"*"` 表示审查全部），放行则调用 handler，拒绝则返回 error ToolMessage。常驻且默认透明。

### 3.6 动态多 agent swarm（本次新增）

`infra/swarm/` 与确定性 fanout 并存，不相互替代（fanout 是 swarm 可调用的有界工具）。详见 [multi-agent.md](multi-agent.md)。文件构成：`registry.py`（深度封顶的 spawn 树与 DM / broadcast）、`runtime.py`（SwarmRuntime 的 spawn-and-run 与完成报告回传父节点）、`plan.py`（VersionedPlan，coordinator 单写）、`conflict.py`（无锁的 file-touch 检测）、`worktree.py`（worktree-per-scope 隔离与集成）。

### 3.7 引擎 API 与桌面

- `server/app.py`：FastAPI 将 SessionEngine 经 REST（health / capabilities / sessions / files）与 WebSocket（流式回合，预留 permission 往返）暴露。引擎为进程内同步，故每个回合在工作线程中运行、经线程安全队列将事件转回 WS，不在事件循环中直接驱动引擎。
- `desktop/`：Tauri v2 外壳（Rust 负责 spawn 与监督 Python sidecar）加 vanilla-TS 前端。打包见 [packaging.md](packaging.md)。

## 4. CLI 入口（cli.py）

| 命令 | 功能 |
|---|---|
| `info` | 打印版本与核心契约（冒烟） |
| `chat` | 起隔离会话并发送一条消息（调试入口） |
| `research` | DeepResearch（两阶段、文件化、带引用） |
| `repl` | 本地交互式多轮对话（常驻会话、流式、可续跑） |
| `serve` | 起引擎 API（REST + WS，供桌面外壳或任意前端调用） |
| `write` | 通用 runtime 对话单发（`/能力 @plugin` 约定，`--session` 续跑） |
| `brief` | grounded-write 一次性驱动（plugin 加 scope JSON） |
| `swarm` | 动态多 agent（coordinator 可 spawn 子 agent 协作） |
| `sessions` | 列举持久会话 |

## 5. 依赖（pyproject extras）

`core` 默认依赖较轻（pydantic、typer、rich、pyyaml）。重依赖按 extra 隔离（隔离纪律的工程化）：`agent`（deepagents、langchain）、`vfs`（mirage-ai）、`pg`（asyncpg、psycopg）、`doc`（docling）、`viz`（matplotlib、seaborn）、`embed`（sentence-transformers、torch，用于 bge-m3 的 GPU 推理）、`desktop`（fastapi、uvicorn、websockets、python-multipart）、`package`（pyinstaller）、`dev`（pytest、ruff、mypy）。

本机的 torch 走 cu128 源（见 pyproject 的 `[[tool.uv.index]]`）。

## 6. 测试

`tests/`（pytest，约 80 项，全部通过，零网络）覆盖：number_check、装配重编号、稳定 id、scope 校验与绑定与门控、plugin lint、配置标识符防线、run_brief 编排（假 provider 加假模型）、工具人审闸、软中断注入、swarm（registry / spawn / plan / 冲突 / 恢复）、基于真实临时 git 仓库的 worktree、模型目录。

端到端实测（真实数据库加 deepseek，`scripts/experiments/`）：四川耕地简报（13 节、DB 证据、数字 grounded、护栏拦截）、研究 fanout（2568 篇、15–18 个并行 agent）、保真探针（60/60）、节点级检索（R@5 为 0.93）、live swarm（coordinator spawn 子 agent，子 agent 运行后回传报告）。

## 7. 已知限制与技术债

- **Mirage 的全局 `open` monkeypatch（上游；residual 已收窄+回归测）**：调查发现 backend 文件 API（read/write/edit/ls）的 workspace 隔离**成立**——两并发 backend 同名路径互不串扰（`test_backend_isolation.py` 钉死）。故 swarm/桌面并发的实际隔离担忧在文件工具路径上不复现。residual 仅 narrow：原始 `builtins.open('/vfs')`（python-execute 直调）的全局 patch 路由在 Mirage 内部、非本仓库可改；缓解=写作会话 `allow_exec=False` 已关掉 execute。
- **同步引擎驱动（可缓解部分已做，残留需 async-native 大改）**：`StudioBackend` 已用**常驻事件循环**替掉 Mirage 每调用 `asyncio.run`（修了 asyncpg 池跨循环失效，见 `mirage_backend.py` §2 加固）；`DeepAgentsSession.aprompt()` 把"工作线程驱动同步引擎"绕行**收敛到引擎一处**（async 生成器 + 队列桥，有测），消除 server/swarm/fanout 的重复手搓。残留：引擎 `prompt()` 仍同步 `.stream()`、并发上限不变——根治需引擎 async-native（连带 Mirage async 安全），是大件重构。
- **deepagents 版本 pin（已核实：pin 即最新稳定）**：实测（`uv pip install --dry-run 'deepagents>=0.7'`）——pin 之上**只有 `0.7.0a1` 预发布（alpha）**，无稳定 0.7+ 可升。故 `0.6.7` 即当前最新稳定、pin 正确不滞后；"升级"=采纳 alpha，不应在已验环境做。（0.7 另移除 `backend.ls_info`，StudioBackend 已补 `ls`/`als` 兼容垫，待 0.7 转正可平滑解 pin。）churn 的根本缓解 = `SessionEngine` Protocol 隔离边界（换 harness 不动 core/业务）。
- **每个新能力的安全中介需手工构建**（§3.3）。
- **核心假设的灵魂未验证**（architecture.md §6）：E3 已建证伪 apparatus + 跑了判断队列**机器侧**（确定性护栏）三领域 ablation（内容依赖）；但 **draft-first 对照与人评金标准未做**（前者需 plan-first 变体、后者需真人）——核心赌注最关键部分仍未测。
- **swarm 涌现行为未端到端验证**：机制层单测充分，但“模型自主决定 spawn 以进行多 agent 协作”的完整 demo 尚未运行（结果不稳定、成本高）。
- **待接线与待建项**：详见 [roadmap.md](roadmap.md)，含执行模式 enforcement、`build(SessionSpec)` 全装配、数据计算骨架与受控计算 sandbox、MCP-backed capability adapter、trajectory recorder、plugin 与 workflow 绑定契约、分层记忆接口、swarm 接入 server 等（平台侧摘要见 platform.md §11）。

## 8. workspace 资源组织与热加载

**一个会话 = 一个 Mirage Workspace（隔离 VFS）**，挂载点（`DeepAgentsSession.__init__` 据 `SessionSpec` 装配）：

| 挂载点 | 资源 | 模式 | 来源 |
|---|---|---|---|
| `/` | 工作区文件夹（DiskResource）| rw | `workspace_root`——manuscript / evidence / trajectory 等产物 |
| `/db/<alias>` | Postgres | 只读 | `spec.db_specs`（结构/抽样走文件视图，JOIN 走 run_sql） |
| `/skills`、`/corpus` | 文件夹 | 只读 | `skills_root` / `spec.corpus_dir` |
| `/loaded/<name>` | 文件夹/文件/URL拉取/git clone | 只读 | `spec.mounts`（热加载，见下） |
| （内部）| cache、`/dev`、observer `/.sessions` | — | Mirage 自建 |

**热加载/卸载（对话中动态增减资源）**，落点：

- **资源类型层** `infra/sources.py`：`classify_source` / `prepare_source`（本地文件夹/文件、http(s) URL→拉取、git→clone、postgres DSN）→ `apply_resource_delta` 增量；`extract_sources`（`@<来源>` 解析）；`make_resource_tools`+`drain_pending`（agent mount 入口的排队/排空）。
- **装配层** `session/build.py`：`SessionSpec.mounts` 模型 · `apply_resource_delta`（纯：算新 spec）· `reconfigure_session`（关旧引擎+`build()` 重建，**同 session_id → SqliteSaver 续线程，对话不断**）。
- **为何 rebuild+resume 而非改 live VFS**：Mirage 仅 `unmount` 公开、加挂无公开 API，改其内部正是 §7 #7 脆弱面；rebuild+resume 复用 `build()`+续跑、避开内部。代价=每次热操作重建引擎（偶发资源变更可接受）。**约束**：须在回合之间（引擎空闲）重配——故 agent 的 `mount_resource` 排队、回合后应用。
- **入口**：REPL（`cli.py repl`）——消息内 `@<路径|URL|DSN|git>` 送 turn 前热加载（本回合可见）；agent 调 `mount_resource`/`unmount_resource`（回合后、下回合可见）；显式 `/load` `/unload` `/resources`。端到端测 `test_hot_reload.py`。
- 仍待：server 端点（桌面热加载）；「地址」的远程 FS 整体挂载（S3/SSH，需 Mirage remote resource，更重）。
