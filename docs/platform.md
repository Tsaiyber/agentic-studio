# 平台：功能承载机制

本文记录 agentic-studio 通用 runtime / harness 的平台设计：一个领域无关的平台如何承载功能（capability / workflow / plugin），涵盖系统骨架、统一契约与注册表、组合与领域派生、执行模式与权限、横切服务。

文档关系：[architecture.md](architecture.md) 论述设计依据（地基与不变量）；本文论述平台的功能承载机制；[engineering.md](engineering.md) 给出各机制的实现位置；[roadmap.md](roadmap.md) 汇总待建项；[open-questions.md](open-questions.md) 放悬而未决的务虚/概念/战略讨论（未落定、想清楚了再迁入上面四份）；[ui-plan.md](ui-plan.md) 桌面 UI 的设计/构建规划（已定决策 + 待定 + 构建阶段）；[ui-design.md](ui-design.md) 博采众长后的 UI 交互设计 + 生态协议判断（参考 palot/cherry/goose/codex/ag-ui）；[ui-build-plan.md](ui-build-plan.md) 把 ui-design 落成可执行的构建计划（阶段/文件/验收/前后端依赖）；[codex-gap-analysis.md](codex-gap-analysis.md) 对标 OpenAI Codex 的模块/功能差距（已有/该补/不做/我们的优势）；[validation-experiments.md](validation-experiments.md) 用本机 cropland 数据让"特色"（组合代数/swarm/grounding）自证的消融实验设计（含数据路径）。

范围边界：本文仅论述平台。单个功能内部如何实现、如何保证质量（grounding、保真、判断队列）属于功能自身的职责，与平台正交（见 architecture.md §5）。

状态标注：本文多数内容为已实现并测试（as-built）；明确标注为 target 的内容指设计已定、接线待补。

---

## 1. 系统骨架：两根正交主轴

系统的组织可分解为两根正交的主轴，外加三条横切原则。将二者混为一条线（例如把 swarm 当作比 workflow 更高的承载层）会导致概念混乱，应予避免。

### 轴一·承载（系统由什么组成）

```
tool  ⊂  capability  ⊂  workflow        plugin（横切：定义/注入 workflow，被 workflow 消费）
```

- **tool**：最小构件（一个能力级动作 / langchain tool）。是 capability 的组成，本身不进注册表。
- **capability**：一组 tool 加 prompt policy 加资源；原子，或带内部循环。
- **workflow**：编排若干 capability 的骨架。
- **plugin**：领域 provider，定义或注入 workflow，并被 workflow 消费。

### 轴二·执行（运行时如何跑）

包含两个耦合但可独立变化的子维度：

- **确定性来源**：声明式 ↔ 涌现式（结构来自 plugin 或私有图，抑或由 agent 在运行中涌现）。
- **并发形态**：单 agent → 确定性 fanout → 动态 swarm。
- `execution_mode`（autonomous / guarded / scripted）是二者常用组合的命名。

两轴正交的判据：同一 workflow 既可声明式地跑确定性 fanout（scripted），也可涌现式地让内部能力自主 spawn（autonomous）。承载（是什么）与执行（如何跑）独立变化，故应分两根轴推理，而非叠成一条阶梯。

### workflow 这一层的内部结构：骨架 × 领域

workflow 不是单一实体，而是“任务模式骨架 × 领域填充”的二维结构：

- **骨架（任务认知模式，数量有限）**：每种骨架定义自身的阶段序列与 grounding 形态。
  - grounded-writing：研究子树加写作子树（检索密集）。
  - 数据计算：了解数据 → 组织数据 → 组织计算环境 → 计算 → 输出结果（计算密集）。
  - 未来可扩展：调研、转换/迁移、监控等。
- **领域（plugin，数量无限）**：注入骨架所需的领域填充（datasource、outline、scope schema、compute spec、output spec）。
  - 耕地时空 → 注入 grounded-writing；水库库容计算 → 注入 数据计算。

### 驱动规律：plugin 的有无决定声明式还是涌现式

- 存在匹配的领域 plugin：结构已知，workflow 声明式执行（scripted / guarded），workflow 自身较薄（仅为编排骨架）。
- 无领域 plugin：结构未知，workflow 涌现式执行（autonomous），agent 自主规划，workflow 自身较厚。

因此“plugin 有无”是 `execution_mode` 在“确定性来源”子维度上的主要选择依据。现有两个实例印证此规律：`grounded-write @cropland` 为声明式（`run_brief` 读 plugin 的 outline.yaml 逐节取数），`deepresearch` 为涌现式（agent 自主决定研究结构）。

### 三条横切原则（不属任一轴，约束全局）

1. **能力可见性边界**（architecture.md 不变量 9）：agent 仅访问能力级动作，实现细节不上升为 agent 可见的 tool。区分的是层次（能力级与实现级），而非名词（capability 与 tool）。
2. **grounding 形态随骨架而变**（architecture.md 不变量 4 的细化）：写作骨架为保真重读来源；计算骨架为可复现计算与溯源。同一原则（交付级可追溯）在不同认知模式下取不同形态。
3. **权限四围栏**（§8.2）横切所有执行。

### 两轴上的 as-built 落点图

把当前实现摆到「确定性来源 × 并发形态」格子上（承载层在格内标注；✅ 已建测 / ◐ 部分 / ○ 仅设计）：

| 确定性来源 ＼ 并发形态 | 单 agent | 确定性 fanout | 动态 swarm |
|---|---|---|---|
| **声明式**（有 plugin → scripted/guarded） | `grounded-write @cropland` ✅（capability+workflow：`run_brief` 逐节取数写作，guarded 档）；`metric-query` db 工具 ✅ | 节级并行写作 ✅（`run_brief` ThreadPool）；figures/tables 确定性渲染 ✅ | ○ scripted swarm 无消费者（`build` 见 scripted→NotImplementedError，纪律 8 不预建） |
| **涌现式**（无 plugin → autonomous） | `chat`/`write`/`repl` 会话 ✅（capability 工具自治） | `deepresearch` ✅（workflow：agent 自主 research fanout，已验 2568 篇） | `cli swarm` + `POST /swarm` ✅（coordinator 自主 spawn 子 agent，C2） |

读法与边界：
- **格内是承载**（capability / workflow）；**tool** 是 capability 的内部构件，不单独占格（不变量 9）。
- **plugin 横切**：`cropland-spatiotemporal` ✅ 注入左上「声明式」格（驱动 grounded-write）；运行期按名解析、多 plugin 可并存一会话（A3 基础设施 ✅，跨 plugin 组合 ○）。
- **空/○ 格非缺陷**：声明式 swarm（左下 fanout 已覆盖确定性并发需求）与 scripted 引擎按纪律 8 待消费者再建。
- 两轴正交的实证：同一 grounded-write 骨架，配 plugin 落「声明式·单/fanout」，无 plugin 时其研究子树落「涌现式·fanout」（deepresearch）。

### 组合的代数状态：规格 / 缺口 / 闭合时机

承载关系（tool ⊏ capability ⊏ workflow）作为一套**组合代数**，当前与目标的形式状态：

- **当前**：`composes` 是**名字可达的自由幺半群**（`compose=集合并`，单位元=∅，`resolve_units` 求闭包）。`⊗` 是**全函数、无接口**——故无法表达"需要/提供""充分性""版本相容"。
- **目标（已知结构，非前沿）**：带接口的**组件组合代数**。每单位声明 `prov/req ⊆ Σ`（Σ=骨架槽位词汇，如 grounded-writing 的 `{Outline, ScopeSchema, EvidenceProvider, Renderer, Style}`）；`⊗` 为**偏运算**（`req' = (req∪req)\prov`），**闭合 ⟺ `req=∅` ⟺ 充分**；构成交换幺半群，外加边界算子 `⌊u⌋`（嵌入为工具→per-单位执行档）与版本约束。
- **缺口分层**（详见 architecture 讨论）：**结构装配层已闭**（确定、可扩、可审计）；**语义契约层**（声明=实现 G1、可见性 enforcement G2、资源需求完备 G5）与**组合代数层**（类型/充分性 G3、plugin-provider 统一 G4、per-单位档 G7、版本 G8）**留白**。
- **本质不可由代数闭合**：跨 plugin 的**语义 JOIN**（异构领域数据合成一个产物）属**骨架算子**（数据计算骨架 B1），不属 `⊗`——`⊗` 只定"哪个 plugin 填哪个槽"。

**闭合时机（判断）**：组合代数的**工程价值随 `骨架数×plugin 数` 增长**；当前 1 骨架/1 plugin，组合肉眼可查，建全代数属投机（纪律 8）+ 有 Σ 锁错风险。故**现在它是设计指南针**（判断组合做法是否推广、定闭合时机），**待第二个骨架（B1）+ 第二个 plugin 出现、组合不再可眼查时再建**。最小先行片：G3（manifest 声明 `provides/requires` + 装配期充分性校验，把 `lint_plugin`/`validate_scope` 的临时检查升成声明式 closure）——可选，把隐式契约自文档化。

---

## 2. 三层视角：runtime / 功能单位 / plugin

§1 从维度分解系统；本节从运行视角看三类参与者。调用形态为 `/<功能> @<plugin> <自然语言需求>`。

- **runtime（平台）**：领域无关的对话 harness，提供横切服务（§9），持有注册表，负责装配。未挂载任何功能时即为普通对话 agent；session 不绑定任何 plugin 或领域，系统提示为薄 runtime 约定（VFS 约定、`/x @y` 消息约定、诚实底线）。
- **功能单位（Unit）**：被承载的对象，分三类 `kind`：
  - **capability**：一组工具加 prompt 片段加资源需求，可为原子操作或带内部循环。例如 `grounded-writing`、`metric-query`。
  - **workflow**：编排单位，组合若干 capability；按 `execution_mode` 分三档（§8）。例如 `grounded-write`（驱动器）、`deepresearch`。
  - **plugin**：领域包，作为 provider——本身不直接运行，而是注册或派生 capability / workflow 并提供领域知识。例如 `cropland-spatiotemporal`。

## 3. 统一功能契约：UnitManifest

平台承载功能的核心是一份统一契约：任何被承载的对象均声明同一份 manifest，平台仅依据该契约装配，不关心内部实现。定义于 `core/unit.py`（纯 Pydantic，可序列化）。

```python
class UnitManifest(BaseModel):
    name: str                          # 唯一名，等于用户可见的 /name
    kind: UnitKind                     # capability | workflow | plugin
    version: str = "0.1.0"
    description: str = ""
    execution_mode: ExecutionMode = AUTONOMOUS   # 自治档（§8）
    # 承载声明（平台据此装配）
    tools: list[str] = []              # capability 提供的工具
    prompt_fragment: str | None = None # 注入系统提示的 policy 片段（即能力 SKILL.md）
    resources: list[ResourceNeed] = [] # 所需服务资源（db / corpus / vfs，懒建）
    routing: str | None = None         # 路由键（默认为 name）
    # 组合与派生
    composes: list[str] = []           # workflow：组合哪些 capability（§6）
    graph_factory: str | None = None   # scripted 模式下的私有子图引用（§8）
    provides: list[str] = []           # plugin：注册或派生哪些功能（§7）
    # targets: list[str] = []          # target：plugin 声明注入哪些 workflow 骨架（§1，见 roadmap A2）
```

契约与代码分离：manifest 可序列化（声明层，进入注册表与 `.session.json`），工具与工厂为代码（实现层，位于功能包内）。此分离使“挂载了哪些功能”可记录、可续跑、可审计。

## 4. 统一注册表：UnitRegistry

平台以单一注册表装载全部功能单位（capability、workflow、plugin 同表），定义于 `core/unit.py::UnitRegistry`。注册来源有两类：

- **内置**：`grounded-writing`、`metric-query`、`grounded-write`、`deepresearch` 在功能包内注册（`workflows/chat_runtime.py::build_default_unit_registry`）。
- **plugin 注册**：扫描 `/skills/<domain>/`，plugin 经 `provides` 将领域功能注册进同一注册表。

> 设计沿革：该机制替代了历史上的两套实现（`CAPABILITY_TOOLSETS` 工具集工厂与 `core.workflow` 的 manifest）。2026-06-21 合并为单一注册表，53 项测试通过，未改动 grounded-write 内核。

## 5. 挂载与可见性

- **挂载（mount）**：本会话实际注入了哪些功能（工具进入 `create_deep_agent(tools=…)`，prompt 片段进入系统提示）。
- **可见（visible）**：`list_skills` 可列出、`launch_skill` 可拉起。

平台令“挂载即可见”。`list_skills` 与 `launch_skill` 仅展示当前会话已挂载（已注入工具）的功能。历史缺陷为：SKILL.md 挂在 `/skills` 即可见，但工具是否注入由另一条列表决定，二者错位导致 agent 拉起一个无法调用其工具的功能。修正方式为：可见性由注册表与已挂载集合共同决定，不再仅依据目录中是否存在文件。

## 6. 组合：workflow 组合 capability

workflow 单位通过 `composes: [capability 名…]` 声明组合；装配器将被组合 capability 的工具与 prompt 片段并入会话。例如，一个“调研加写作”的 workflow 声明 `composes: ["research", "grounded-write"]`，会话即同时具备两者的工具，policy 片段叠加。

## 7. plugin 作为 provider

plugin 通过 `provides` 注册领域功能（将领域 capability / workflow 加入注册表），并提供领域知识（SKILL、outline、style、datasource）。更换 plugin 即更换领域。

- **领域注入**：plugin 提供新 capability（如某领域的取数能力），挂入 `/skills` 即可被会话消费。
- **领域派生**：plugin 提供与通用功能同名或同角色的功能以覆盖之（如 cropland 专用绘图覆盖通用绘图）。在平台层面即“注册表中同名功能，plugin 版本优先”（`register(override=True)`）。此处不引入复杂的合并或继承引擎；若出现复杂覆盖需求再行评估。
- 现有的 `outline.yaml`（大纲与 scope schema）、`datasource.yaml`（数据源）、`style.md`（文风）即领域知识的落地形式。`datasource.yaml` 中的 `dsn_env` 被读出并登记进 manifest 的 `resources`（懒连接）。

plugin 与 workflow 的关系是双向的：plugin 可定义或派生 workflow（经 `provides`），workflow 亦可消费一个或多个 plugin 的填充。当前实现以装配期的 `composes` 固定组合，且实践中为单 plugin；运行期动态编排多个 plugin（如空间数据分析由多个领域 plugin 组成）为 target（见 roadmap A3）。

## 8. 执行模式、自治档与权限围栏

平台同时承载“全自主探索”与“强约束交付”两类任务，由 manifest 的 `execution_mode` 决定。`execution_mode` 是 §1 轴二的命名组合。

### 8.1 三档执行模式

| 模式 | 控制结构 | 适用场景 |
|---|---|---|
| autonomous（默认） | 涌现，deepagents 默认循环；agent 自主 plan、调用工具、自主拉起子 agent | 松约束、探索性、可恢复、无复现或硬保证要求 |
| guarded | 涌现，叠加强制工序与有界 fanout，禁止裸 spawn | 要求某步必然发生、需审批闸、需限制爆炸面 |
| scripted | 私有 langgraph 子图（`graph_factory`），固定拓扑与停止条件 | 强约束：要求复现、阶段恢复或硬闸 |

升档判据为：若某项硬性要求无法信任一个涌现 agent 每次都满足，则属强约束，不应使用 autonomous。命中以下任一条件即声明 guarded 或 scripted：必须保证某步发生（grounding、保真）；存在不可逆、高成本或对外动作（需审批）；要求可复现；长任务需在阶段边界可恢复；需限制成本或爆炸面；存在质量 SLA。升档以灵活性为代价，换取涌现无法提供的保证。

确定性来源由结构是否预先已知决定，而结构主要来自领域 plugin（§1 驱动规律）：存在匹配的领域 plugin 时结构已知，倾向 scripted / guarded；无领域 plugin 时结构未知，倾向 autonomous。因此 plugin 的有无是 `execution_mode` 的主要选择依据。

三档对外为同一种功能单位（同一 manifest、挂载、路由），仅装配时走不同的引擎路径（§10）。

> 状态：执行档在 `build()` 已**真差异化**——scripted 派发到该 workflow 的引擎工厂（私有子图；无 factory 即拒绝，平台拒绝"声明强约束却走全自主路径"）；guarded 禁运行期注入工具/裸 spawn + allow_exec=False。仍待：guarded「强制工序集」的具体语义（无消费者前不预建，纪律 8）。

### 8.2 四道权限围栏

| 围栏 | 约束对象 | 设定者 | 代码落点（enforce 在哪） |
|---|---|---|---|
| 1 挂载集 | 仅可访问本会话已挂载的功能（§5） | 人 / SessionSpec | `session/build.py::resolve_units`+`build`（仅注入已解析单位的工具） |
| 2 policy 门 | 单个动作 allow / block / pause（暂停并等待批准） | 三层 policy | `infra/approval.py::HumanApprovalMiddleware`（装于 DeepAgentsSession，默认透明） |
| 3 sandbox | `allow_exec`、只读挂载、不暴露 DSN、库只读、受控计算环境 | 会话配置 | `session/build.py::_construct(allow_exec=…)`（build()=False 受限 / build_session=True 原始）；DSN 经 MetricStore、库只读池 |
| 4 预算与上限 | token、fanout 深度与宽度、递归、调用次数 | 会话与 capability 声明 | `infra/swarm/registry`（spawn 深度封顶）+ `infra/research/fanout` 的 max_depth/width/concurrency |

四道围栏分散在不同层（装配 / 中间件 / swarm），但每道的 enforce 落点单一可查（上表「代码落点」列，与 `session/build.py` 模块 docstring 同源）。

围栏之内，agent 按其 `execution_mode` 自治；跨越高杠杆点时由人采样介入（判断队列或审批 pause）。自治是围栏内的可调项，围栏本身不可由 agent 突破。多 agent 的 spawn 深度封顶即第 4 道围栏的落地（见 [multi-agent.md](multi-agent.md)）。

- autonomous 模式允许 agent 自主拉起子 agent（委派）。
- guarded / scripted 模式禁止裸 spawn，多 agent 仅可经受控 fanout（planner 控树，深度、宽度、预算硬封顶）。

第 3 道围栏的“受控计算环境”服务于数据计算骨架：该骨架需执行计算代码，但不应打开 `allow_exec`（会令 agent 经子进程读取 DSN 或 env、绕过安全中介）。正确形态是隔离的受控计算 sandbox（无 DSN、env、网络访问，仅运行纯计算并读取已组织好的数据），见 roadmap B1。

## 9. 横切服务

平台提供以下横切服务，功能按需使用。

| 服务 | 实现位置 | 要点 |
|---|---|---|
| 会话 | `DeepAgentsSession`（langgraph thread 加 checkpointer） | `.session.json` 记录产品语义；`SqliteSaver` 落于 `workspace/.thread.sqlite`，支持跨进程续跑；`sessions.json` 用于列举与恢复 |
| 工作区 VFS | 每会话一个 Mirage Workspace | 挂载三类源：`/`（产物，rw）、`/db/<alias>`（只读 Postgres）、`/corpus`（参考文档，只读）、`/skills`（SKILL.md，只读）。产物落盘即 workspace-as-state |
| 模型切换 | `infra/llm.py` 的 `provider:model` 加 `infra/providers/catalog.py` 模型目录 | DeepSeek 走 OpenAI 兼容端点；按档路由（coordinator 用 frontier，leaf 用 cheap） |
| 分层记忆 | 短期为 checkpointer 线程态，工作为 workspace VFS，长期为索引（bge-m3） | target：三层统一读写接口；跨会话长期记忆先设计后建（roadmap F2） |
| 网络 | `infra/web.py` | Jina / Tavily 搜索与抓取，`enable_web` 开关；缺少 key 时静默跳过 |
| 自动 compact | deepagents summarization middleware | 让位于 workspace-as-state：以落盘产物为单一真相，会话尾部可被压缩；功能汇报前先 read-from-artifact，压缩对话尾部不丢失真相 |

## 10. 装配：SessionSpec 到引擎

`SessionSpec`（`core/unit.py`，可序列化进 `.session.json`）声明挂载哪些功能及服务配置：

```python
class SessionSpec(BaseModel):
    session_id: str
    workspace_root: str
    units: list[str] = []        # 挂载哪些功能单位
    plugins: list[str] = []      # 挂载哪些 plugin（领域）
    model: str = "deepseek:deepseek-chat"
    db_specs: list[tuple[str, str]] = []   # (alias, dsn)
    corpus_dir: str | None = None
    enable_web: bool = False
    title: str = ""
    created: str = ""            # 外部注入的时间戳
```

装配流程：扫描 plugins 并注册其 provides；解析 units（composes 递归并入）；校验 resources 可满足；建立平台服务（workspace、checkpointer、web）；收集工具、prompt 片段与 closers；调用引擎；写入 `.session.json`。

引擎绑定按 execution_mode 分三路：

- autonomous 与 guarded：调用 `create_deep_agent(...)`，走 deepagents（基于 langgraph）默认循环。绝大多数功能走此路径。
- scripted：由该 workflow 的 `graph_factory` 产生一张私有 langgraph 子图。
- langgraph 始终是底层引擎（默认循环经 deepagents，或 scripted 子图），不被替换。

`session/build.py::build(spec, *, skills_root, registry=…, extra_tools=…, system_prompt=…)` 是统一装配主路径：`resolve_units` 展开 units（workflow 的 composes 递归并入）→ capability 工具；按最严执行档分派（autonomous/guarded 走 deepagents 默认循环；**scripted 暂无消费者 → `NotImplementedError`**，不预建私有子图引擎）；应用闸1（仅注入已解析单位的工具；**guarded 额外禁运行期注入工具/裸 spawn**）、闸3（`allow_exec` 默认 deny），并做 db/corpus 资源校验（dsn_env 须在 env 或 db_specs；corpus 路径须存在；否则装配期报错）。`build_chat_session` 已收敛为 `build()` 的薄封装。仍为 target：跨 plugin 组合（A3，依赖 A2）、续跑全接线（roadmap F1/A3）。

## 11. 待建项

以下为已成形的待建项摘要，完整路线（动机、依赖、优先级）见 [roadmap.md](roadmap.md)。

- 承载与契约：能力可见性纪律落地、plugin 与 workflow 的绑定契约、运行期动态编排多个 plugin。
- workflow 骨架：数据计算骨架与受控计算 sandbox、计算 grounding。
- 执行：`execution_mode` 的 guarded / scripted 真实 enforcement、swarm 接入 server、autonomous 会话默认注入 swarm 工具。
- 生态：MCP-backed capability adapter（将外部 MCP server 包装为 UnitManifest 挂入注册表）。
- 学习与评测基础设施：trajectory recorder（结构化决策轨迹）、评测与监控层、核心假设的证伪实验。
- 装配与持久化：`build(SessionSpec)` 全装配、分层记忆统一接口。
