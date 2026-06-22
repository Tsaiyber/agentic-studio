# 平台：功能承载机制

本文记录 agentic-studio 通用 runtime / harness 的平台设计：一个领域无关的平台如何承载功能（capability / workflow / plugin），涵盖统一的注册与挂载、功能契约、组合与领域派生、执行模式与权限、横切服务。

文档关系：[architecture.md](architecture.md) 论述设计依据（地基与不变量）；本文论述平台的功能承载机制；[engineering.md](engineering.md) 给出各机制的实现位置。

范围边界：本文仅论述平台。单个功能内部如何实现、如何保证质量（grounding、保真、判断队列）属于功能自身的职责，与平台正交（见 architecture.md §5）。

状态标注：本文多数内容为已实现并测试（as-built）；明确标注为 target 的内容指设计已定、接线待补。

---

## 1. 三层模型：runtime / 功能单位 / plugin

调用形态为 `/<功能> @<plugin> <自然语言需求>`。

- **runtime（平台）**：领域无关的对话 harness，提供横切服务（§8），持有注册表，负责装配。未挂载任何功能时即为普通对话 agent；session 不绑定任何 plugin 或领域，系统提示为薄 runtime 约定（VFS 约定、`/x @y` 消息约定、诚实底线）。
- **功能单位（Unit）**：被承载的对象，分三类 `kind`：
  - **capability**：一组工具加 prompt 片段加资源需求，可为原子操作或带内部循环（“开闭环”属其内部实现）。例如 `grounded-writing`、`metric-query`。
  - **workflow**：编排单位，组合若干 capability；按 `execution_mode` 分三档（§7）。例如 `grounded-write`（驱动器）、`deepresearch`。
  - **plugin**：领域包，作为 provider——本身不直接运行，而是注册或派生 capability / workflow 并提供领域知识。例如 `cropland-spatiotemporal`。

## 2. 统一功能契约：UnitManifest

平台承载功能的核心是一份统一契约：任何被承载的对象均声明同一份 manifest，平台仅依据该契约装配，不关心内部实现。定义于 `core/unit.py`（纯 Pydantic，可序列化）。

```python
class UnitManifest(BaseModel):
    name: str                          # 唯一名，等于用户可见的 /name
    kind: UnitKind                     # capability | workflow | plugin
    version: str = "0.1.0"
    description: str = ""
    execution_mode: ExecutionMode = AUTONOMOUS   # 自治档（§7）
    # 承载声明（平台据此装配）
    tools: list[str] = []              # capability 提供的工具
    prompt_fragment: str | None = None # 注入系统提示的 policy 片段（即能力 SKILL.md）
    resources: list[ResourceNeed] = [] # 所需服务资源（db / corpus / vfs，懒建）
    routing: str | None = None         # 路由键（默认为 name）
    # 组合与派生
    composes: list[str] = []           # workflow：组合哪些 capability（§5）
    graph_factory: str | None = None   # scripted 模式下的私有子图引用（§7）
    provides: list[str] = []           # plugin：注册或派生哪些功能（§6）
```

契约与代码分离：manifest 可序列化（声明层，进入注册表与 `.session.json`），工具与工厂为代码（实现层，位于功能包内）。此分离使“挂载了哪些功能”可记录、可续跑、可审计。

## 3. 统一注册表：UnitRegistry

平台以单一注册表装载全部功能单位（capability、workflow、plugin 同表），定义于 `core/unit.py::UnitRegistry`。注册来源有两类：

- **内置**：`grounded-writing`、`metric-query`、`grounded-write`、`deepresearch` 在功能包内注册（`workflows/chat_runtime.py::build_default_unit_registry`）。
- **plugin 注册**：扫描 `/skills/<domain>/`，plugin 经 `provides` 将领域功能注册进同一注册表。

> 设计沿革：该机制替代了历史上的两套实现（`CAPABILITY_TOOLSETS` 工具集工厂与 `core.workflow` 的 manifest）。2026-06-21 合并为单一注册表，53 项测试通过，未改动 grounded-write 内核。

## 4. 挂载与可见性

- **挂载（mount）**：本会话实际注入了哪些功能（工具进入 `create_deep_agent(tools=…)`，prompt 片段进入系统提示）。
- **可见（visible）**：`list_skills` 可列出、`launch_skill` 可拉起。

平台令“挂载即可见”。`list_skills` 与 `launch_skill` 仅展示当前会话已挂载（已注入工具）的功能。历史缺陷为：SKILL.md 挂在 `/skills` 即可见，但工具是否注入由另一条列表决定，二者错位导致 agent 拉起一个无法调用其工具的功能。修正方式为：可见性由注册表与已挂载集合共同决定，不再仅依据目录中是否存在文件。

## 5. 组合：workflow 组合 capability

workflow 单位通过 `composes: [capability 名…]` 声明组合；装配器将被组合 capability 的工具与 prompt 片段并入会话。例如，一个“调研加写作”的 workflow 声明 `composes: ["research", "grounded-write"]`，会话即同时具备两者的工具，policy 片段叠加。

## 6. plugin 作为 provider

plugin 通过 `provides` 注册领域功能（将领域 capability / workflow 加入注册表），并提供领域知识（SKILL、outline、style、datasource）。更换 plugin 即更换领域。

- **领域注入**：plugin 提供新 capability（如某领域的取数能力），挂入 `/skills` 即可被会话消费。
- **领域派生**：plugin 提供与通用功能同名或同角色的功能以覆盖之（如 cropland 专用绘图覆盖通用绘图）。在平台层面即“注册表中同名功能，plugin 版本优先”（`register(override=True)`）。此处不引入复杂的合并或继承引擎；若出现复杂覆盖需求再行评估。
- 现有的 `outline.yaml`（大纲与 scope schema）、`datasource.yaml`（数据源）、`style.md`（文风）即领域知识的落地形式。`datasource.yaml` 中的 `dsn_env` 被读出并登记进 manifest 的 `resources`（懒连接）。

## 7. 执行模式、自治档与权限围栏

平台同时承载“全自主探索”与“强约束交付”两类任务，由 manifest 的 `execution_mode` 决定。

### 7.1 三档执行模式

| 模式 | 控制结构 | 适用场景 |
|---|---|---|
| autonomous（默认） | 涌现，deepagents 默认循环；agent 自主 plan、调用工具、自主拉起子 agent | 松约束、探索性、可恢复、无复现或硬保证要求 |
| guarded | 涌现，叠加强制工序与有界 fanout，禁止裸 spawn | 要求某步必然发生、需审批闸、需限制爆炸面 |
| scripted | 私有 langgraph 子图（`graph_factory`），固定拓扑与停止条件 | 强约束：要求复现、阶段恢复或硬闸 |

升档判据为：若某项硬性要求无法信任一个涌现 agent 每次都满足，则属强约束，不应使用 autonomous。命中以下任一条件即声明 guarded 或 scripted：必须保证某步发生（grounding、保真）；存在不可逆、高成本或对外动作（需审批）；要求可复现；长任务需在阶段边界可恢复；需限制成本或爆炸面；存在质量 SLA。升档以灵活性为代价，换取涌现无法提供的保证。

三档对外为同一种功能单位（同一 manifest、挂载、路由），仅装配时走不同的引擎路径（§9）。

> target：guarded / scripted 的真实 enforcement（强制工序集，以及平台拒绝“声明强约束却走全自主路径”）尚待构建。当前 `grounded-writing` 标注为 `GUARDED`，但护栏 enforcement 为占位。

### 7.2 四道权限围栏

| 围栏 | 约束对象 | 设定者 |
|---|---|---|
| 1 挂载集 | 仅可访问本会话已挂载的功能（§4） | 人 / SessionSpec |
| 2 policy 门 | 单个动作 allow / block / pause（暂停并等待批准） | 三层 policy |
| 3 sandbox | `allow_exec`、只读挂载、不暴露 DSN、库只读 | 会话配置 |
| 4 预算与上限 | token、fanout 深度与宽度、递归、调用次数 | 会话与 capability 声明 |

围栏之内，agent 按其 `execution_mode` 自治；跨越高杠杆点时由人采样介入（判断队列或审批 pause）。自治是围栏内的可调项，围栏本身不可由 agent 突破。多 agent 的 spawn 深度封顶即第 4 道围栏的落地（见 [multi-agent.md](multi-agent.md)）。

- autonomous 模式允许 agent 自主拉起子 agent（委派）。
- guarded / scripted 模式禁止裸 spawn，多 agent 仅可经受控 fanout（planner 控树，深度、宽度、预算硬封顶）。

## 8. 横切服务

平台提供以下横切服务，功能按需使用。

| 服务 | 实现位置 | 要点 |
|---|---|---|
| 会话 | `DeepAgentsSession`（langgraph thread 加 checkpointer） | `.session.json` 记录产品语义；`SqliteSaver` 落于 `workspace/.thread.sqlite`，支持跨进程续跑；`sessions.json` 用于列举与恢复 |
| 工作区 VFS | 每会话一个 Mirage Workspace | 挂载三类源：`/`（产物，rw）、`/db/<alias>`（只读 Postgres）、`/corpus`（参考文档，只读）、`/skills`（SKILL.md，只读）。产物落盘即 workspace-as-state |
| 模型切换 | `infra/llm.py` 的 `provider:model` 加 `infra/providers/catalog.py` 模型目录 | DeepSeek 走 OpenAI 兼容端点；按档路由（coordinator 用 frontier，leaf 用 cheap） |
| 分层记忆 | 短期为 checkpointer 线程态，工作为 workspace VFS，长期为索引（bge-m3） | target：三层统一读写接口；跨会话长期记忆先设计后建 |
| 网络 | `infra/web.py` | Jina / Tavily 搜索与抓取，`enable_web` 开关；缺少 key 时静默跳过 |
| 自动 compact | deepagents summarization middleware | 让位于 workspace-as-state：以落盘产物为单一真相，会话尾部可被压缩；功能汇报前先 read-from-artifact，压缩对话尾部不丢失真相 |

## 9. 装配：SessionSpec 到引擎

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

当前装配入口为 `session/build.py::build_chat_session`（已实现，按 capabilities 列表注入）。完整的 `build(SessionSpec)`（组合、资源懒建、续跑全接线）为 target。

## 10. 待建项（target）

- `execution_mode` 的 guarded / scripted 真实 enforcement（§7.1）。
- `build(SessionSpec)` 全装配与续跑接线（§9）。
- 分层记忆统一读写接口与跨会话长期记忆（§8）。
- 重型 workflow（`graph_factory`）首个实例（deepresearch）接通。
- 自动 dispatch（当前依赖提示约定 `/功能 @plugin`，复杂 dispatch 留待第二消费者）。
- 功能可演化层（工序、深度、演化）——属功能成熟度与远期事项，与平台正交。
