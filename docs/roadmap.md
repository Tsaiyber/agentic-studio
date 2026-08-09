# 路线图

本文汇总已成形的待建项。设计依据见 [architecture.md](architecture.md)，承载机制见 [platform.md](platform.md)，实现现状见 [engineering.md](engineering.md)；本文不重述设计，仅记录“建什么、为何建、依赖、状态”。

状态取值：已建（as-built）、设计已定（待实现）、待设计。

---

## 1. 已建快照（as-built，2026-06-22）

- **grounded-write 内核**：研究子环、递归 fanout、写作微环、number_check 数字护栏、figures/tables 确定性渲染、判断队列。
- **能力与 plugin**：`grounded-writing`、`metric-query`；首个 plugin `cropland-spatiotemporal`（端到端验证）。
- **检索与数据**：三粒度检索（bge-m3 加 MMR）、DB 双通道（run_sql 与 MetricStore 安全中介）。
- **平台**：单一 `UnitRegistry`、挂载即可见、持久会话（SqliteSaver）。
- **多 agent**：确定性 fanout（既有）加动态 swarm（registry / runtime / plan / conflict / worktree）、provider 模型目录、软中断、工具人审闸。
- **决策轨迹**：trajectory recorder（消费 SessionEvent 落 `workspace/trajectory.jsonl`，roadmap E1）。
- **入口与分发**：CLI（含 `serve`/`repl`/`swarm`）、引擎 API（FastAPI REST+WS）、Tauri 外壳骨架、PyInstaller 打包验证（87MB exe）。

---

## 2. 待建项

每项格式为：动机 / 落点 / 依赖 / 状态。

### A. 承载与契约

- **A1 能力可见性纪律落地**
  动机：落实“agent 只访问能力级动作”（architecture.md 不变量 9）。
  落点：审查现有能力，确认仅暴露能力级动作；为新能力增加 lint（实现细节不得注册为 tool）。
  依赖：无。状态：设计已定（轻量）。

- **A2 plugin 与 workflow 的绑定契约**
  动机：支持“plugin 注入匹配的 workflow 骨架”（platform.md §1），当前为隐式假设。
  落点：`UnitManifest` 增加 `targets`（plugin 声明注入哪些 workflow 骨架）；workflow 校验 plugin 是否提供所需填充（datasource / outline / compute spec / output spec）。
  依赖：无。状态：已建（`UnitManifest.targets` 字段、`UnitRegistry.validate_targets` 校验 plugin targets 指向真实 workflow；`scan_plugins` 默认给含 outline.yaml 的 plugin 设 `targets=["grounded-write"]`；单测加 live 验证。校验 plugin 填充齐备的更强版本待 B1 的骨架填充需求声明）。

- **A3 运行期动态编排多个 plugin**
  动机：一个 workflow 由多个领域 plugin 组成（如空间数据分析）。
  落点：workflow 在运行期发现并组织多个 plugin，替代装配期固定 `composes` 的单 plugin 模式。
  依赖：A2。状态：**已建（运行期基础设施 + 写作骨架跨-plugin 组合）**。① 基础设施：capability 工具按名解析 plugin（`gw_generate(plugin=…)`/`db_*(plugin=…)`）、`chat_runtime._pset` 懒建+缓存+登记会话级关闭（多 plugin 并存一会话、资源各自隔离）。② 组合：`grounded_brief.run_brief_multi`/`compose_briefs`——多 plugin 各跑一篇 brief（独立子工作区、各自 datasource）→ 合成一篇多领域报告（**合集语义**：每 plugin 一节、保留各自证据/引用）；2 单测。仍待：单产物内跨 plugin 共享 scope 的更深组合（跨域取数 + 统一计算），属数据计算骨架，随 **B1** 定义。

### B. workflow 骨架

- **B1 数据计算骨架与受控计算 sandbox**
  动机：第二种 workflow 骨架（了解数据 → 组织数据 → 组织计算环境 → 计算 → 输出，platform.md §1）；首个领域为水库库容计算。
  落点：数据计算骨架的阶段编排；受控计算 sandbox（隔离环境，无 DSN / env / 网络，仅运行纯计算并读取已组织数据，落于权限围栏第 3 道，platform.md §8.2）——区别于打开 `allow_exec`。
  依赖：A2（plugin 绑定）。状态：**已建（三档：简单/中等/复杂）**——`ComputeSandbox`(同步秒级) + `infra/compute_jobs.py::ComputeJobRunner`(异步长作业：提交即返回、状态落盘跨进程、可取消、超时自执行) + `core/compute_plan.py` + `infra/compute_graph.py`(计算图：多分支/循环/**每步检查点**，poll 驱动幂等推进，指纹驱动增量重跑)。`data-compute` **已与 grounded-writing 并列注册为 workflow 骨架**（GUARDED，共用 number-check 原语）→「骨架可复数」成为注册表里的结构事实。26 测。**设计已转向**（见 data-compute-skeleton.md §7，原「research-loop→writing-microloop」框法作废）：骨架本质是 agent 编排的**异步**计算。仍待：图的并发闸；首个领域 plugin 接入（geoio 现为 capability）。

- **B2 计算 grounding**
  动机：计算骨架的交付级 grounding 形态（architecture.md 不变量 4）：结果 ⊆ 计算 ⊆ 输入，过程可复现、构造即有据。
  落点：记录公式 / 代码 / 输入 / 计算环境；将 number_check 的“确定性、构造即有据”哲学扩展到计算溯源。
  依赖：B1。状态：**已建（承载层）**——每个作业/每一步产 `manifest.json`（inputs/code/outputs 的 sha256 + python + stdout），「结果⊆计算⊆输入、可复现」由此可第三方复核；**检查点复用同一份指纹**，不另造状态。仍待：把交付物里的数字经 `number-check` 对齐计算产物（与写作骨架共用同一原语，manifest 即证据源）。

### C. 执行与多 agent

- **C1 execution_mode 真实 enforcement**
  动机：当前 guarded / scripted 为占位（platform.md §8.1）。
  落点：定义 guarded 的强制工序集；接通 scripted 的 `graph_factory`；平台拒绝“声明强约束却走全自主路径”的装配。
  依赖：guarded 工序集的定义。状态：**已建**——`build()` 三档真差异：scripted→**派发到该 workflow 的引擎工厂**（私有子图，`factory(spec)->SessionEngine`；声明 scripted 却无 factory→拒绝，即"平台拒绝声明强约束却走全自主"）；guarded→禁运行期注入工具（裸 spawn）+ allow_exec=False；autonomous→放行。2 单测（无 factory 拒绝 / 有 factory 派发）。仍待：guarded「强制工序集」的具体语义（无消费者前不预建，纪律 8）。

- **C2 swarm 接入 server**
  动机：使桌面应用可启动 swarm（CLI 已打通）。
  落点：`server/app.py` 增加 swarm 的 REST / WS 接线。
  依赖：无。状态：**REST + WS 流式 均已建**（`POST /swarm` run-to-completion；`WS /swarm/stream` coordinator 经引擎 `aprompt()` **实时**回事件 + 末帧 `swarm_done`；fake-runtime 端点测 3 例，含 websocket）。C2 完成。

- **C3 autonomous 会话默认注入 swarm 工具**
  动机：普通自治会话可直接使用 spawn 等能力。
  落点：~~`build_chat_session` 加开关~~。
  依赖：无。状态：**已重新界定（subsumed）**——swarm 工具必须绑 `SwarmRuntime`（spawn 进它），裸会话注入会得到无 runtime 的死工具。故"普通会话用 swarm"经 `SwarmRuntime.open_root` 起会话来提供，入口 = `cli swarm` + `POST /swarm`（C2）。不做裸 flag。

- **C4 运行期控制回路（停止 / 插话 / 预算）**
  动机：北极星是「稀缺的人类判断操控尽可能大的复杂度」，其前提是人**能随时介入**。审计发现三条断裂：
  ① 停止是假停——前端 abort 只断 SSE，`aprompt` 的工作线程仍把整回合跑完（继续烧 token、继续写工作区、结果仍落 checkpointer）；
  ② 软中断（Inbox + 注入点 D）已建且有测，但 **server 无任何端点调 `post_message`**，UI 侧三个用途（agent 间通信 / 判断队列注入 / 用户插话）全部够不着；
  ③ 权限围栏 4 名为「预算/深度」，实现只有 swarm spawn 深度，chat 会话**无 token/成本/步数上限**。
  落点：`CancelToken` + `RunCancelled`（`infra/soft_interrupt.py`），`SoftInterruptMiddleware` 在**两个安全点**检查——注入点 D（`before_model`）与点 C（`wrap_tool_call`，工具执行前），故取消永远落在 tool_use/tool_result 配对之外；`prompt()` 捕获转成 `cancelled` 事件（不是 error），回合收尾复位令牌；`aprompt()` 在消费方离场时自动 `cancel()`（这是①的根因修复）；`POST /sessions/{sid}/cancel` 与 `POST /sessions/{sid}/interrupt` 走 `SessionManager.peek()`（不为了操作而**建**引擎）；`/agui` 把 `cancelled` 映射为 RUN_FINISHED；预算闸 = `recursion_limit`（每回合图步数硬顶，默认 60；LangGraph 默认 25 对带工具长任务偏紧）+ 会话累计成本 `max_cost_usd` 超额拒绝开新回合，二者经 `AS_MAX_STEPS` / `AS_MAX_COST_USD` 在单一构造点 `_construct` 读取，坏值回落默认而非静默拆闸。
  依赖：无。状态：**已建**。18 测（含一条**集成测**：真 LangGraph 图里运行中取消 → 得 `cancelled`，零 API 调用；纯单测直接调 middleware，抓不到「LangGraph 包异常」这类回归）。
  仍待：`urgent` 的工具间强制中止（点 C 现为协作式：抛在工具执行**前**，不打断已在执行的工具）；成本上限的 UI 呈现与按会话配置。

- **C5 harness 前沿补齐（prompt caching / 思考外露）**
  动机：审计发现两处纯赚的缺口——① Anthropic 的 prompt caching 需**显式** `cache_control`，此前完全没用（长 system prompt + 十几个工具 schema 每回合重传）；② 模型的思考（Anthropic adaptive thinking / DeepSeek `reasoning_content`）被 `_text_of` 静默丢弃，用户看不到 agent 在想什么。
  落点：`infra/prompt_cache.py::AnthropicPromptCache`（`wrap_model_call` 钩子）——请求前缀顺序是 `tools → system → messages`，故断点落在 **system 最后一个 block**，一举缓存住「工具 schema + system prompt」这段每回合完全一致的前缀；幂等（已有断点不叠，Anthropic 最多 4 个）；按 `_llm_type=="anthropic-chat"` 判别，其余 provider 透传（DeepSeek 是服务端自动缓存）。**不缓存历史消息**：需每回合挪断点且缓存写入贵 25%，收益/风险比不划算。
  思考外露：新增 `reasoning_delta` 事件（`_reasoning_of` 兼容 Anthropic thinking block 与 DeepSeek `additional_kwargs.reasoning_content`），`/agui` 映射为 `ReasoningMessageChunkEvent`（客户端 `transformChunks` 合成 START/CONTENT，物化成 `role=reasoning` 消息），前端渲染为默认折叠的「思考」块；思考与正文分流，message_id 不同，不混进 `text_delta`。
  依赖：无。状态：**已建**。13 测。其中两条是**验真接口**的集成测（fake request 的单测抓不到）：`system_message` 是 `ModelRequest.override` 的合法 key；真 `ChatAnthropic._get_request_payload` 的 `system` 段确实带上 `cache_control`（block 形状写错的话 Anthropic 会**静默不缓存**，只有查真 payload 才知道）。另经插桩确认 deepagents 的真图确实调用 `wrap_model_call`。

### D. 生态接轨

- **D1 MCP-backed capability adapter**
  动机：与主流工具挂载标准 MCP 接轨，使外部生态的 MCP server 可无缝挂载（不止挂自写能力）。
  落点：新增一类 capability，其实现为 MCP client；包装为 `UnitManifest`(kind=capability) 挂入同一注册表。底层 LangGraph 与 Claude API 已支持 MCP connector。
  依赖：无。状态：**已建（适配层 + live stdio 客户端）**。适配层 `mcp_adapter.py`（`mcp_capability`/`register_mcp_capability`）+ **live**：`infra/mcp_client.py` 最小**同步** stdio 客户端（JSON-RPC 握手 / tools.list / tools.call，零额外依赖，避开官方 async 客户端与同步引擎 #8 的冲突）+ `register_mcp_stdio` 注册为 capability（装配时连接、工具包装、关闭器随会话）。对真实 in-repo MCP server 跑协议 e2e，5 单测。仍待：HTTP/SSE transport（当前仅 stdio）。

### E. 学习与评测基础设施

- **E1 trajectory recorder**
  动机：结构化记录决策轨迹，服务后续学习与证伪实验；主流共识为“厚度转向基础设施”。
  落点：订阅 `SessionEvent` 加判断队列裁决加人介入，落为结构化轨迹（observation → action → outcome → 人裁决）。轨迹中最高价值的监督信号由检索 / 证据 / 验证 / 判断队列产出。
  依赖：无。状态：**已建且已补全监督信号**（契约 `core/trajectory.py`、记录器 `infra/trajectory.py`、接入 `DeepAgentsSession.prompt` 旁路落 `workspace/trajectory.jsonl`）。
  2026-07-07 补全（此前只记工具名与成败，E3 与"从轨迹学 triage"拿不到可学的东西）：
  ① **工具参数与结果**入轨迹——`args` 按 key 脱敏（dsn/password/token/key/secret，含裸 DSN 口令）+ 长值截断，`result` 留 1000 字预览（全文本在 workspace，需要时回读，workspace-as-state）；
  ② **判断队列裁决**入轨迹——`record_judgment()`，由 `POST /sessions/{sid}/judgments/{item_id}` 旁路补记（裁决可能发生在无会话运行时；轨迹写不动不让裁决失败）；
  ③ 顺带修两个潜在 bug：工具此前按 **tool_name** 配对（同名工具并行/重复调用会互相覆盖，`is_error`/结果挂错）→ 改按 `tool_call_id`；`_index` 每次从 0 重来（续跑/旁路追加撞车）→ 改为接续已有行数。
  10 + 1 测（含两条回归）。

- **E2 评测与监控层**
  动机：当前仅有轻量溯源，评测与监控薄弱。
  落点：faithfulness 回归指标、判断队列质量度量、成本追踪。
  依赖：E1（部分）。状态：待设计。

- **E3 核心假设的证伪实验**
  动机：验证项目的核心主张——draft-first、判断队列、人在环采样是否真正提升可操作复杂度上限（architecture.md §6）。这是当前最大的未决风险，战略优先级最高。
  落点：对照实验（对同一复杂任务开启/关闭 draft-first 与判断队列，测量人付出的判断次数与时间、产出可交付度）。
  依赖：E1（轨迹数据）。状态：apparatus 已建（`agentic_studio/eval/`：`metrics.py` 从 brief_state / judgment_queue / trajectory 抽取自动代理度量——完成率、保真失败、高杠杆 open 项；`experiment.py` 比较表与“弱占优”证伪判读；`scripts/experiments/falsify.py` 比较器在现有产物上即可运行、无需 LLM；9 单测加真实 cropland 工作区实跑）。**phase-2 进展**：写作微环 guardrail toggle 已建（`compose.write_section` / `run_brief` 的 `guardrail` 参数——仅控制确定性自纠修复是否执行；number_check 始终测量并入队，故 OFF 无检测盲区，对照公平）。toggle 已建于两路：`run_brief`（DB 路径）与 `generate_v0`（corpus 路径）。两次活体对照：
（1）**cropland**（`falsify_run.py`，四川省 §1+§4，DeepSeek，verifier 关）——同任务同完成率 80%：护栏 ON → `repairs=3` 触发、交付物未着地数字 0；OFF → 18（§1.2 即 16）、高杠杆入队 11。`repairs=3` 证明差异源于护栏修复而非生成偶然 → 护栏在数字密集任务**挣得其位**。
（2）**洪水预测 corpus**（`falsify_run_corpus.py`，research-once-write-twice，bge-m3 缓存）——双方未着地数字均 0、`repairs=0`：护栏未触发（定性综述无派生数字可修）→ **inconclusive**。
（3）**长江·水坝船闸 md**（`falsify_run_changjiang.py`，单本子集 0.57MB；全 16MB 语料本机 fresh embed 内存受限 ~2h，故取最数字密集的单本）——§2 船闸节护栏 ON `repairs=1` 触发并修好、OFF 留 1 个未着地数字 → **弱正**。
**发现（三领域）：护栏价值内容依赖**——数字密集内容（cropland DB 18→0、长江工程参数 1→0，均 `repairs>0` 触发）挣得其位，不论来源是 DB 还是检索 md；定性综述（洪水）惰性（无错可修=安全行为）。
（4）**组件 sweep**（`falsify_sweep.py`，cropland §1，full/no-guard/no-expand）：guardrail 管保真（no-guard 泄漏 2 未着地数字、高杠杆入队 2），expand 管完整性（no-expand 体量 −26%、+1 字数不足缺口）——apparatus 三轴擅测保真+负担，完整性仅 chars 可见、不进占优判读。
（5）apparatus 精化：`falsification_verdict` 区分「三轴全等=无可测差异(inconclusive)」与「严格 Pareto 占优=反证」，避免把 0-0 平局误报为反证（+1 tie 单测）。
**灵魂证伪（需人类被试，AI 无法独力完成）**：核心赌注是「draft-first + 判断队列 + 人在环采样抬高**人**可操作的复杂度上限」——本质是人的判断带宽，代理度量测不到（造 proxy-only draft-first 会测错对象、误导）。**研究设计（已定、待跑）**：同一复杂任务，N 名被试 × 2 条件（draft-first vs plan-first＝先批大纲再写）；用 E1 trajectory recorder + 判断队列裁决日志记「人付出的判断次数/时间」，盲评产出可交付度；比「单位人判断撬动的可交付复杂度」。**需**：~~plan-first 变体~~（已建）+ ~~测量结构~~（已建）+ 被试招募 + 盲评流程 + 跑。**已建的脚手架（everything up to the human）**：① plan-first 变体（`compose.write_section(plan_first=…)`，`generate_v0`/`run_brief` 已接，ablation 可跑，2 测）；② 人评测量结构（`eval/human_eval.py`：`HumanEvalRecord` 记可交付度/判断次数/时间、`compare_human` 单被试方向判读、`aggregate_human` 按条件聚合+样本量门槛，5 测）。**只剩真人**：招募被试、各跑两条件、读数填入 → `aggregate_human` 出聚合 + 配对检验。**非人评的剩余代码**：长江整库 embed 优化（分批/瘦身）。诚实边界：脚手架不验证假设、不替代人评——单被试只给方向，结论需 N 被试 + 统计检验；灵魂仍待人类被试。

### F. 装配与持久化

- **F1 build(SessionSpec) 全装配**
  动机：完整的声明式装配与续跑（platform.md §10）。
  落点：组合递归并入、资源懒建、续跑全接线。
  依赖：无。状态：**主路径已建**（`session/build.py::build(spec)`：`resolve_units` 展开 composes、按最严执行档分派、scripted→NotImplementedError、闸1/闸3 应用；`build_chat_session` 收敛为薄封装；db/corpus 资源校验（dsn_env 在 env/db_specs；corpus 路径须存在；装配期报错）+ guarded 禁运行期工具；**续跑已接线**（build() 路径 SqliteSaver 持久线程态 + swarm snapshot/restore + server `/history` 重开即续；`test_resume_wiring` 锁住持久化通道）；单测 + no-LLM 构造 smoke，118 测全过）。仍待：跨 plugin 组合（A3，依赖 A2）。

- **F2 分层记忆统一接口**
  动机：短期 / 工作 / 长期三层记忆当前各自为政（platform.md §9）。
  落点：统一读写接口；跨会话长期记忆先设计后建。
  依赖：无。状态：**统一接口已建**（`infra/memory.py::Memory`：工作记忆 note/read/notes 落 `workspace/memory`、短期 recent 经 `history_fn`、长期 recall 经注入 searcher；3 单测）。仍待：跨会话**持久**长期索引、接入会话装配默认提供 Memory。

### G. 桌面与分发

- **G1 桌面应用 P1–P4**
  动机：交付桌面形态（前端、权限审批 UI、@文件）。
  落点：`desktop/` 前端与 Rust 外壳。
  依赖：C2（swarm 接入）为可选增强。状态：进行中（骨架已建）。

- **G2 fastembed-rs 瘦身**
  动机：移除 torch 以缩减分发体积（可行性已验证，见 packaging.md §2）。
  落点：经 PyO3 封装 bge-m3，替换 `infra/corpus/embed.py` 的 Embedder 后端，重算语料并验证 R@5。
  依赖：无。状态：设计已定。

- **G3 打包与 bundle 打磨**
  动机：可分发的 exe。
  落点：PyInstaller sidecar 加 Tauri bundle（图标、自更新）。
  依赖：G2（瘦身后）。状态：进行中。

---

## 3. 依赖与建议顺序

```
E1 trajectory recorder ──▶ E3 证伪实验（战略最高）
                       └─▶ E2 评测监控

A2 plugin↔workflow 绑定 ──▶ B1 数据计算骨架+受控 sandbox ──▶ B2 计算 grounding
                        └─▶ A3 多 plugin 编排

A1 能力可见性纪律（独立，轻量）
D1 MCP adapter（独立）
C1/C2/C3 执行与 swarm 接线（独立）
F1/F2 装配与记忆（独立）
G1/G2/G3 桌面与分发（独立线）
```

建议分批：

- **近期（低成本、解锁后续或纠正纪律）**：A1（可见性纪律）、A2（绑定契约）、E1（轨迹记录，是 E3 与未来学习的前提）。
- **中期（产品扩展与生态）**：B1+B2（数据计算骨架，依赖 A2）、D1（MCP 接轨）、C1（执行模式 enforcement）。
- **战略（验证核心主张）**：E3（证伪实验，依赖 E1）——优先级最高，应尽早安排可独立测的小规模版本，不必等全链路就绪。
- **交付线（可并行）**：G1–G3 桌面与分发、C2/C3 swarm 接入。
