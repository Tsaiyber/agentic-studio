# 平台：怎么承载功能

本文是 agentic-studio **通用 runtime/harness 的平台设计**：一个领域无关的平台如何承载功能（capability / workflow / plugin）——统一的注册与挂载、功能契约、组合与领域派生、执行模式与权限、横切服务。

- 与另两份的关系：[`architecture.md`](architecture.md) 讲**为什么**（地基/不变量）；本文讲**平台怎么承载功能**；[`engineering.md`](engineering.md) 讲**实现在哪个文件**。
- **范围边界**：本文只谈**平台**。单个功能内部如何实现、如何保证质量（grounding/保真/判断队列），是功能自己的事，与平台正交（见 `architecture.md` §5）。
- 状态标注：本文多数为 **as-built**（已实现并测试）；明确标 *target* 的是设计已定、接线待补。

---

## 1. 三层：runtime / 功能单位 / plugin

调用形态：`/<功能> @<plugin> <自然语言需求>`。

- **runtime（平台）**：领域无关的对话 harness。提供横切服务（§8），持有**注册表**，负责**装配**。**不挂功能时即普通对话 agent**；session 不绑定任何 plugin/领域，系统提示是薄 runtime 约定（VFS 约定、`/x @y` 消息约定、诚实底线）。
- **功能单位（Unit）**：被承载的东西，三种 `kind`：
  - **capability**：一组工具 + prompt 片段 + 资源需求（原子或带内部环；「开闭环」是其内部事）。例：`grounded-writing`、`metric-query`。
  - **workflow**：编排单位，组合若干 capability；按 `execution_mode` 分三档（§7）。例：`grounded-write`（驱动器）、`deepresearch`。
  - **plugin**：领域包，作 **provider**——本身不直接运行，而是**注册/派生** capability/workflow 并提供领域知识。例：`cropland-spatiotemporal`。

## 2. 统一功能契约：UnitManifest

平台承载功能的核心，是**一份统一契约**：任何要被承载的东西都声明同一份 manifest，平台只认这份、不关心内部实现。落在 `core/unit.py`（纯 Pydantic，可序列化）。

```python
class UnitManifest(BaseModel):
    name: str                          # 唯一名 = 用户可见 /name
    kind: UnitKind                     # capability | workflow | plugin
    version: str = "0.1.0"
    description: str = ""
    execution_mode: ExecutionMode = AUTONOMOUS   # 自治档（§7）
    # —— 承载声明（平台据此装配）——
    tools: list[str] = []              # capability 提供的工具
    prompt_fragment: str | None = None # 注入系统提示的 policy 片段（= 能力 SKILL.md）
    resources: list[ResourceNeed] = [] # 需要的服务资源（db/corpus/vfs；懒建）
    routing: str | None = None         # 路由键（默认 = name）
    # —— 组合与派生 ——
    composes: list[str] = []           # workflow：组合哪些 capability（§5）
    graph_factory: str | None = None   # scripted 时的私有子图引用（§7）
    provides: list[str] = []           # plugin：注册/派生哪些功能（§6）
```

**契约与代码分离**：manifest 可序列化（声明，进注册表与 `.session.json`），工具/工厂是代码（实现，在功能包里）。这让「挂了什么功能」可记录、可续跑、可审计。

## 3. 统一注册表：UnitRegistry

**一张注册表装全部功能单位**（capability/workflow/plugin 同表），`core/unit.py::UnitRegistry`。注册来源两类：
- **内置**：`grounded-writing`、`metric-query`、`grounded-write`、`deepresearch` 在功能包里注册（`workflows/chat_runtime.py::build_default_unit_registry`）。
- **plugin 注册**：扫 `/skills/<domain>/`，plugin 经 `provides` 把领域功能注册进同一张表。

> **血脉**：这替掉了历史上的两套机制（`CAPABILITY_TOOLSETS` 工具集工厂 + `core.workflow` 的 manifest）。2026-06-21 合并为单一 registry，53 测试绿、未动 grounded-write 内核。

## 4. 挂载与可见性

- **挂载（mount）** = 本会话实际注入了哪些功能（工具进 `create_deep_agent(tools=…)`、prompt 片段进系统提示）。
- **可见（visible）** = `list_skills` 能看到、可被 `launch_skill` 拉起。

**挂载 = 可见**（修「广告但没装备」）：`list_skills`/`launch_skill` 只展示**当前会话已挂载（已注入工具）的功能**。历史 bug 是「SKILL.md 挂在 `/skills` 就可见，但工具是否注入由另一条列表决定」，二者错位 → agent 拉起一个调不到工具的功能。修法：可见性由注册表 + 已挂载集合共同决定，不再单看目录里有没有文件。

## 5. 组合：workflow 组合 capability

workflow 单位用 `composes: [capability 名…]` 声明组合；装配器把被组合 capability 的工具与 prompt 片段并入会话。例：一个「调研+写作」workflow `composes: ["research", "grounded-write"]`，会话即同时具备两者工具，policy 片段叠加。

## 6. plugin 作 provider（领域注入与派生）

plugin 经 `provides` **注册**领域功能（把领域 capability/workflow 加入注册表），并提供领域知识（SKILL/outline/style/datasource）。**换 plugin 即换领域。**

- **领域注入**：plugin 提供新 capability（如某领域取数能力），挂进 `/skills` 即可被会话消费。
- **领域派生**：plugin 提供**与通用功能同名/同角色**的功能来覆盖（如 cropland 专用绘图覆盖通用绘图）——平台层面就是「注册表里同名功能，plugin 版优先」（`register(override=True)`）。不需要复杂合并/继承引擎；真出现复杂覆盖再议。
- 现有 `outline.yaml`（大纲+scope schema）/ `datasource.yaml`（数据源）/ `style.md`（文风）即领域知识的落地。`datasource.yaml` 的 `dsn_env` 读出登记进 manifest 的 `resources`（懒连）。

## 7. 执行模式、自治档与权限围栏

平台同时承载「全自主探索」与「强约束交付」两类任务，由 manifest 的 `execution_mode` 决定。

### 7.1 三档执行模式
| 模式 | 控制结构 | 适用 |
|---|---|---|
| **autonomous**（默认） | 涌现，deepagents 默认循环；agent 自主 plan/调工具/**自主拉子 agent** | 松约束、探索性、错了可恢复 |
| **guarded** | 涌现 + 强制工序 + **有界 fanout、禁裸 spawn** | 要某步一定发生、要审批闸、要限爆炸面 |
| **scripted** | 私有 langgraph 子图（`graph_factory`），固定拓扑/停止条件 | 强约束：要复现、要阶段恢复、要硬闸 |

**何时爬档**：这个硬要求，你能不能信任一个涌现 agent 每次都满足？不能 → 强约束 → 别用 autonomous。命中以下任一声明 guarded/scripted：必须保证某步一定发生（grounding/保真）；不可逆/高成本/对外动作（要审批）；要可复现；长任务要阶段边界可恢复；要限成本/爆炸面；有质量 SLA。**爬档买「涌现给不了的保证」，代价是灵活性。**

三档对外是**同一种功能单位**（同一 manifest/挂载/路由），只是装配走不同引擎路径（§9）。

> *target*：`guarded`/`scripted` 的真 enforcement（强制工序集、平台拒绝「嘴上强约束、身子全自主」）待建。当前 `grounded-writing` 标了 `GUARDED` 但护栏 enforcement 是占位。

### 7.2 四道权限围栏（永远在，定「最多能干到哪」）
| 围栏 | 限什么 | 谁设 |
|---|---|---|
| **1 挂载集** | 只能碰本会话已挂载的功能（§4） | 人 / SessionSpec |
| **2 policy 门** | 单动作 allow / block / **pause（停下等批）** | 三层 policy |
| **3 sandbox** | `allow_exec`、只读挂载、不见 DSN、库只读 | 会话配置 |
| **4 预算 / 上限** | token、fanout 深度/宽度、递归、调用次数 | 会话 + capability 声明 |

围栏之内 agent 按其 `execution_mode` 自治；跨高杠杆点人采样（判断队列 / 审批 pause）。**自治是围栏内的旋钮，围栏本身不可由 agent 突破。** 多 agent 的 spawn 深度封顶就是第 4 道围栏的落地（见 [`multi-agent.md`](multi-agent.md)）。

- **autonomous** 允许 agent 自主拉子 agent（委派）。
- **guarded/scripted** 禁裸 spawn，多 agent 只能经受控 fanout（planner 控树、深度/宽度/预算硬封顶）。

## 8. 横切服务（平台提供，功能按需用）

| 服务 | 落点 | 要点 |
|---|---|---|
| **会话** | `DeepAgentsSession`（langgraph thread + checkpointer） | `.session.json` 记产品语义；`SqliteSaver` 落 `workspace/.thread.sqlite` 跨进程续跑；`sessions.json` 列举/恢复 |
| **工作区 VFS** | 一会话一个 Mirage Workspace | 挂三类源：`/`（产物，rw）、`/db/<alias>`（只读 Postgres）、`/corpus`（参考文档，只读）、`/skills`（SKILL.md，只读）。产物落盘 = workspace-as-state |
| **模型切换** | `infra/llm.py` `provider:model` + `infra/providers/catalog.py` 模型目录 | DeepSeek 走 OpenAI 兼容端点；按档路由（coordinator=frontier / leaf=cheap） |
| **分层记忆** | 短期=checkpointer 线程态 / 工作=workspace VFS / 长期=索引（bge-m3） | *target*：三层统一读/写接口；跨会话长期记忆先设计后建 |
| **网络** | `infra/web.py` | Jina/Tavily 搜索+抓取，`enable_web` 开关；缺 key 静默跳过 |
| **自动 compact** | deepagents summarization middleware | **让位 workspace-as-state**：以落盘产物为单一真相，会话尾可被压缩；功能汇报前 read-from-artifact，压掉对话尾不丢真相 |

## 9. 装配：SessionSpec → 引擎

`SessionSpec`（`core/unit.py`，可序列化进 `.session.json`）声明挂哪些功能 + 服务配置：

```python
class SessionSpec(BaseModel):
    session_id: str
    workspace_root: str
    units: list[str] = []        # 挂哪些功能单位
    plugins: list[str] = []      # 挂哪些 plugin（领域）
    model: str = "deepseek:deepseek-chat"
    db_specs: list[tuple[str, str]] = []   # (alias, dsn)
    corpus_dir: str | None = None
    enable_web: bool = False
    title: str = ""
    created: str = ""            # 外部注入时间戳
```

装配流程：扫 plugins → 注册其 provides；解析 units（composes 递归并入）；校验 resources 可满足；建平台服务（workspace/checkpointer/web）；收集工具 + prompt 片段 + closers；调引擎；写 `.session.json`。

**引擎绑定（按 execution_mode 三路）**：
- **autonomous / guarded** → `create_deep_agent(...)`（deepagents on langgraph 默认循环）。绝大多数功能走这条。
- **scripted** → 该 workflow 的 `graph_factory` 产一张私有 langgraph 子图。
- **langgraph 始终是底层引擎**（默认循环经 deepagents，或 scripted 子图），不被替换。

> 当前装配入口是 `session/build.py::build_chat_session`（已实现，按 capabilities 列表注入）。完整 `build(SessionSpec)`（组合/资源懒建/续跑全接线）是 *target*。

## 10. 开放问题 / 待建（target）
- `execution_mode` 的 guarded/scripted **真 enforcement**（§7.1）。
- `build(SessionSpec)` 全装配 + 续跑接线（§9）。
- 分层记忆统一读/写接口 + 跨会话长期记忆（§8）。
- 重型 workflow（`graph_factory`）首个实例（deepresearch）接通。
- 自动 dispatch（当前靠提示约定 `/功能 @plugin`，复杂 dispatch 留第二消费者）。
- 功能可演化层（工序/深度/演化）——功能成熟度与将来的事，与平台正交，远期。
