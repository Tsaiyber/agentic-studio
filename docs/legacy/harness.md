# agentic-studio 通用 Runtime + Harness 设计:承载功能的平台

本文是 agentic-studio **通用 runtime/harness 的平台设计记录**。它定义一个**领域无关**的平台,如何**承载功能**(capability / workflow / plugin):统一的注册与挂载、功能契约、组合与领域派生、重型 workflow 承载,以及平台横切服务(会话 / 工作区 / 模型 / 记忆 / 网络 / compact)。

- 版本:v0.4(设计稿 + P0 已实现)
- 最近更新:2026-06-21
- 与另两份文档的关系:
  - [`architecture.md`](architecture.md) —— **为什么**:北极星、控制论、grounded-write、八不变量。
  - [`engineering.md`](engineering.md) —— **现在怎么搭(as-built)**:§13 三层 runtime/能力/plugin。
  - 本文(`harness.md`)—— **平台怎么承载功能(target)**:统一承载契约 + 横切服务。
- **范围边界**:本文只谈**平台**(承载功能)。**单个功能内部如何实现、如何保证质量(grounding/保真/判断队列)、如何可演化**,是**功能自己的事 + 将来的事**,与平台正交,集中放在 [附录 A](#附录-a将来层让功能可演化)。
- **实现状态(2026-06-21)**:P0 + §30 前两步**已落地并测试**(53 例全绿,未动已验证的 grounded-write 内核)——统一契约 + 单一注册表(`core/unit.py`)、挂载=可见(§8)、plugin 作 provider 入表(§11)、单一注册表替掉两套(§29)、`SessionSpec` 契约(§21)、cli `--capabilities`。**待做**:`execution_mode` 的 guarded/scripted 真 enforcement(§12/§26#7)、`build(SessionSpec)`/续跑全接线(§21)、分层记忆统一接口(§27)、演化引擎(附录 A,远期)。各节标注以本条为准。

---

## 目录

**第一部分 · 定位**
1. 平台 vs 功能(正交)
2. 设计目标(从需求导出)
3. 与 §13 现状的关系

**第二部分 · 总体形态**
4. 三层:runtime(平台) / 功能单位 / plugin(领域 provider)
5. 总体数据流

**第三部分 · 承载功能(核心)**
6. 功能单位(Unit)与统一契约
7. 统一注册表
8. 挂载与可见性
9. 路由 / dispatch
10. 组合(workflow 组合 capability)
11. plugin 作 provider(领域注入与派生)
12. 执行模式、自治档与权限围栏
13. 生命周期与资源

**第四部分 · 平台服务(横切)**
14. 会话管理
15. 工作区 VFS(文档-库-文件夹)
16. 模型切换
17. 分层记忆(先设计)
18. 网络
19. 自动 compact
20. sandbox / 安全(轻)

**第五部分 · 装配**
21. SessionSpec 与装配流程
22. 引擎绑定(轻 / 重两路)

**第六部分 · 落地**
23. 与 §13 的映射与缺口
24. 构建次序与闸门
25. 里程碑
26. 开放问题

**附录**
- A. 将来层:让功能可演化(工序 / 深度 / 演化)
- B. 术语表

---

# 第一部分 · 定位

## 1. 平台 vs 功能(正交)

> **决策 1(平台与功能正交)**:平台**不关心一个功能内部如何实现**(工具袋 / 内部循环 / 私有子图),只负责:**把功能挂上来、给它平台服务、在功能之间路由**。功能的内部质量(grounding、保真、判断队列)与可演化性,是功能自己的关注点,平台不内建、不强加(放 [附录 A])。

这条边界是本文的组织原则。它带来两个直接后果:
1. **平台可以先建,不必等"功能内部怎么写"定案**——二者解耦。
2. **北极星(可操作复杂度上限)由功能承载**(grounded-write 等),**平台的价值是让"承载一个功能"变得统一、干净、可复用**。平台是放大器的底座,不是放大器本身。

## 2. 设计目标(从需求导出)

| # | 需求(原话归纳) | 本文机制 |
|---|---|---|
| G1 | core session 管理 | §14 |
| G2 | tool / workflow / skill(plugin) 注册挂载 | §6–§8 统一契约 + 注册表 + 挂载 |
| G3 | 自动 compact | §19 |
| G4 | workspace 管理(文档-数据库-文件夹) | §15 |
| G5 | 模型切换 | §16 |
| G6 | 分层记忆(先设计) | §17 |
| G7 | 网络搜索 | §18 |
| G8 | 功能由 capability/workflow/plugin(开闭环)承载 | §4、§6 |
| G9 | 由现有能力组合 workflow | §10 |
| G10 | plugin 注入领域派生 | §11 |
| G11 | 注册重型 langgraph workflow | §12 |

## 3. 与 §13 现状的关系

`engineering.md` §13 已实现三层雏形,平台已七八成可用。本文是对它的**收口与补缺**,**不另起**。真正的缺口(详见 §23):

1. **注册表不统一**:`CAPABILITY_TOOLSETS`(工具集工厂)与 `core/workflow.py` 的 manifest 是两套机制。
2. **功能契约弱**:功能现在只是"返回工具列表",缺一个统一的"挂上来要声明什么"。
3. **挂载有漏**:metric-query 的"广告但没装备"——`list_skills` 列出了它,但 `capabilities` 没注入其工具,agent 拉起后调不到(turn 1 评审发现)。
4. **重型 workflow 没接通**:`graph_factory` 是占位。
5. **分层记忆未统一**:checkpointer / VFS / 索引三套各自为政。

---

# 第二部分 · 总体形态

## 4. 三层:runtime(平台) / 功能单位 / plugin(领域 provider)

- **runtime(平台)**:领域无关的对话 harness。提供横切服务(会话/工作区/模型/记忆/网络/compact),持有**注册表**,负责**装配**。不挂功能时即普通对话 agent。
- **功能单位(Unit)**:被承载的东西,三种 kind:
  - **capability**:一组工具 + prompt 片段 + 资源需求(原子或带内部环;"开闭环"是其内部事)。
  - **workflow**:编排单位。按 `execution_mode` 分三档(全自主 / 带护栏 / 显式编排 langgraph 子图,§12)。
  - **plugin**:领域包,作 **provider**——它本身不直接运行,而是**注册/派生** capability/workflow 并提供领域知识(SKILL/outline/style/datasource)。
- **plugin(领域)**:挂进 `/skills` 即被发现;声明 `provides` 把领域功能注册进平台。

> 调用形态(沿用 §13):`/<功能> @<plugin> <自然语言需求>`。

## 5. 总体数据流

```mermaid
flowchart TB
    spec["SessionSpec(挂哪些功能 + 服务配置)"] --> load["扫描 plugin → 注册表(§7)"]
    load --> mount["挂载选定功能单位(§8)"]
    mount --> svc["接入平台服务:会话/工作区/模型/记忆/网络(§14-19)"]
    svc --> assemble["装配器(§21)→ create_deep_agent"]
    assemble --> engine["引擎:deepagents on langgraph(轻);或私有子图(重,§12/§22)"]
    engine --> route["运行期:按 /功能 @plugin 路由到功能(§9)"]
```

---

# 第三部分 · 承载功能(核心)

## 6. 功能单位(Unit)与统一契约

平台承载功能的核心,是一个**统一的功能契约**:任何要被平台承载的东西,都声明同一份 manifest。这替掉 §13 里"功能=返回工具列表"的隐式约定。

```python
class ResourceNeed(BaseModel):
    kind: Literal["db", "corpus", "vfs"]   # 需要的服务资源类型
    ref: str                                # db: dsn_env / corpus: 路径 / vfs: 挂载点
    mode: Literal["read", "rw"] = "read"

class UnitManifest(BaseModel):
    name: str                               # 唯一名,= 用户可见 /name
    kind: Literal["capability", "workflow", "plugin"]
    version: str = "0.1.0"
    description: str = ""
    execution_mode: Literal["autonomous", "guarded", "scripted"] = "autonomous"  # 自治档(§12)

    # —— 承载声明(平台据此装配)——
    tools: list[str] = []                   # 该功能提供的工具(capability)
    prompt_fragment: str | None = None      # 注入系统提示的 policy 片段(= 能力 SKILL.md)
    resources: list[ResourceNeed] = []      # 需要的服务资源(DB/corpus/VFS)
    routing: str | None = None              # 路由键(默认 = name)

    # —— 组合与派生 ——
    composes: list[str] = []                # workflow:组合哪些 capability(§10)
    graph_factory: str | None = None        # execution_mode="scripted" 时的私有子图(§12)

    # —— plugin 作 provider ——
    provides: list[str] = []                # plugin:注册/派生哪些 capability/workflow(§11)
    knowledge: KnowledgeBundle | None = None# plugin:SKILL/outline/style/datasource

    # —— 生命周期 ——
    # setup/teardown 由工厂在装配/关闭时执行;连接关闭器登记进会话 closers(§13/§23)
```

> **决策 2(统一契约)**:capability / workflow / plugin 共用一份 `UnitManifest`,以 `kind` 区分;字段按需填。**平台只认这份契约**,不关心功能内部实现。这是"承载功能"的核心抽象。

> **决策 3(契约与代码分离)**:manifest 可序列化(声明),工具/工厂是代码(实现)。manifest 进注册表与 `.session.json`;代码在功能包里。这让"挂了什么功能"可记录、可续跑、可审计。

## 7. 统一注册表

> **决策 4(单一注册表)**:用**一张注册表**装全部功能单位,替掉 §13 的 `CAPABILITY_TOOLSETS` + `core/workflow.py` manifest 两套。

```python
class UnitRegistry:
    def register(self, m: UnitManifest, factory: Callable) -> None: ...
    def get(self, name: str) -> tuple[UnitManifest, Callable]: ...
    def list(self, kind: str | None = None) -> list[UnitManifest]: ...
```

注册来源两类:
- **内置**:`grounded-write`、`metric-query`、`research`、`plotting`… 在各自功能包里注册。
- **plugin 注册**:扫描 `/skills/<domain>/`,plugin 的 manifest 经 `provides` 把领域功能注册进同一张表(§11)。

## 8. 挂载与可见性

**挂载(mount)** = 这个会话实际注入了哪些功能(其工具进 `create_deep_agent(tools=…)`、prompt 片段进系统提示)。**可见(visible)** = `list_skills` 能看到、可被 `launch_skill` 拉起。

> **决策 5(挂载=可见,修"广告但没装备")**:`list_skills`/`launch_skill` **只展示当前会话已挂载(已注入工具)的功能**。turn 1 的 bug 根因是"SKILL.md 被挂在 `/skills` 就可见,但其工具是否注入由另一条 `capabilities` 列表决定",二者错位 → agent 拉起一个调不到工具的功能。修法:可见性由注册表 + 已挂载集合共同决定,**不再单看 `/skills` 目录里有没有文件**。

## 9. 路由 / dispatch

- **默认(沿用 §13)**:薄 runtime 系统提示约定 `/<功能> @<plugin> <需求>`;模型据 `routing` 键命中功能,先 `launch_skill` 读其 `prompt_fragment`,再按指引调其工具。
- **平台职责**:提供 `routing` 键 → 功能的映射;不命名功能时为普通对话。
- 复杂 dispatch(自动选功能、多功能编排)留后(第二消费者闸门)。

## 10. 组合(workflow 组合 capability)

> **决策 6(组合 = 列 capability)**:workflow 单位用 `composes: [capability 名…]` 声明组合;装配器把被组合 capability 的工具与 prompt 片段并入会话。这满足 G9"由现有能力组合 workflow"。

例:一个"调研+写作"workflow `composes: ["research", "grounded-write"]`,会话即同时具备两者工具,policy 片段叠加。

## 11. plugin 作 provider(领域注入与派生)

> **决策 7(plugin 是 provider,不是被运行单位)**:plugin 经 `provides` **注册**领域功能(把领域 capability/workflow 加入注册表),并提供 `knowledge`(SKILL/outline/style/datasource)。换 plugin 即换领域。

- **领域注入**:plugin 提供一个新 capability(如某领域的取数能力),挂进 `/skills` 即可被会话消费。
- **领域派生**:plugin 提供一个**与通用功能同名/同角色**的功能来覆盖(如 cropland 专用绘图覆盖通用绘图)——平台层面就是"注册表里同名功能,plugin 版优先"。**不需要复杂的合并/继承引擎**;真出现两个以上覆盖用例再议(§26 开放问题)。
- 现有 `outline.yaml`(大纲+scope schema)/`datasource.yaml`(数据源)/`style.md`(文风)即 `KnowledgeBundle` 的落地(§13.2/13.3 保留)。

## 12. 执行模式、自治档与权限围栏

平台同时承载"全自主探索"与"强约束交付"两类任务。差别由功能在 manifest 里声明的 **`execution_mode`** 决定。这是平台权限/自治模型的核心。

### 12.1 三档执行模式

| 模式 | 控制结构 | 自治程度 | 适用 |
|---|---|---|---|
| **autonomous(全自主,默认)** | 涌现,无预定义;deepagents 默认循环 | agent 自主 plan / 调工具 / **自主拉子 agent** | 松约束、探索性、错了可恢复、不要复现/硬保证 |
| **guarded(带护栏)** | 涌现 + 强制工序(深度/policy pause)+ **有界 fanout、禁裸 spawn** | 自主但被护栏框住 | 要某步一定发生、要审批闸、要限爆炸面 |
| **scripted(显式编排)** | 私有 langgraph 子图(`graph_factory`),固定拓扑/停止条件 | 低(按图走) | **强约束**:要复现、要阶段恢复、要硬闸(如 deepresearch 重计算多流程) |

> **决策 8(scripted = 私有子图)**:`execution_mode="scripted"` 时 `graph_factory` 非空,装配器为该 workflow 构建私有 langgraph 子图(拓扑/停止条件自定),接通 §13 占位。满足 G11。
>
> **决策 11(默认全自主,三档可声明)**:`execution_mode` 默认 `autonomous`;三档对外是**同一种功能单位**(同一 manifest / 挂载 / 路由),只是装配走不同引擎路径(§22)。**爬档买"涌现给不了的保证",代价是灵活性。**

### 12.2 何时该爬档(强约束判据)

判据一句话:**这个硬要求,你能不能信任一个涌现 agent 每次都满足?不能 → 强约束 → 别用 autonomous。**

命中以下任一,声明 `guarded` 或 `scripted`:
- 必须保证某步**一定**发生(grounding / 保真)——涌现会漏
- **不可逆 / 高成本 / 对外**动作——要审批闸
- 要**可复现**(审计 / 回归)——涌现天生不可复现
- 长任务要在**阶段边界可恢复**——要显式 checkpoint
- 要**限成本 / 爆炸面**——fanout / 递归不能放飞
- 有**质量 SLA**——每次都得达标

呼应 `architecture.md` §5.2 / §22.9:默认流畅单环,只在上述触发时升档。

### 12.3 四道权限围栏(永远在,定"最多能干到哪")

无论哪档,自治都装在四道围栏内:

| 围栏 | 限什么 | 谁设 |
|---|---|---|
| **1 挂载集** | 只能碰本会话**已挂载**的功能;够不到没挂的(§8) | 人 / SessionSpec |
| **2 policy 门** | 单动作 allow / block / **pause(停下等批)**(§18) | 三层 policy |
| **3 sandbox** | allow_exec、只读挂载、不见 DSN、库只读(§20) | 会话配置 |
| **4 预算 / 上限** | token、fanout 深度 / 宽度、递归、调用次数 | 会话 + capability 声明 |

围栏之内,agent 按其 `execution_mode` 自治;跨高杠杆点人采样(judgment queue / 审批 pause)。**自治是围栏内的旋钮,围栏本身不可由 agent 突破。**

> **决策 12(强约束不许裸自主跑)**:平台对 `execution_mode != autonomous` 的功能,**拒绝在裸自主路径下装配**(类比深度护栏,但管执行约束)。即:声明了强约束,就必须真上护栏 / 子图,不能"嘴上强约束、身子全自主"。

### 12.4 自治与 spawn(澄清)

- **autonomous**:**允许 agent 自主拉子 agent**(委派)——这是全自主的一部分,适合错了可恢复的探索任务。
- **guarded / scripted**:**禁裸 spawn**,多 agent 只能经**受控 fanout**(planner 控树、深度 / 宽度 / 预算硬封顶,`architecture.md` §7),保证爆炸面有界、可复现。

## 13. 生命周期与资源

- 功能经 `resources` 声明所需服务资源(DB DSN 走 env、corpus 路径、VFS 挂载点);**懒建**(查 schema/列功能不要求 DSN 可连,§13.10 C 已落地)。
- 连接等资源的关闭器在首次取数时登记进会话 `closers`(**传引用**,§13.10 A);`Session.close()` 统一执行。
- 安全收口沿用 §13.6(`allow_exec=False`、只读挂载、稳定 id)。

---

# 第四部分 · 平台服务(横切)

## 14. 会话管理

- **建**:`DeepAgentsSession`(langgraph thread + checkpointer);`.session.json` 记产品语义(corpus/model/title/created)。
- **续跑**:`SqliteSaver` 落 `workspace/.thread.sqlite`(§13.10 已落地);读 `.session.json` → 同 `session_id`+workspace 重装配。
- **历史**:`DeepAgentsSession.history()`(经 `get_state` 取可见 human/ai 文本,供 UI 恢复;本分支已加)。
- **注册表**:`sessions.json`/`session_registry`(列举/恢复)。

> **决策 13(人交互模型:对话 + 就地 artifact,不向人呈现队列)**:人脸上的界面是**对话**(流动来回)+ **就地 engage 工作区 artifact**(对着草稿/证据/图反应),**不是一张排序工单表**。理由:人做知识工作是在情境里、流动地、又判又导地 engage 材料;把问题抽象成 sorted queue 是机器视角,会把人从材料里拽出来(`architecture.md` §6 draft-first 的本意正是"对着具体草稿高带宽判断")。
>
> **决策 14(判断队列保留——但归机器内解,不呈人)**:queue / triage / 杠杆排序**不删**,降为**机器内部控制信号**:agent 用它决定每个不确定项 **自修 / 就地在对话里冒出来 / 内部留置**(= §13.10 D15 三环的中环)。这同时**化解了 §8 那个"未解的 triage 难题"**——triage 难,是因为它原本对着**人**(要匹配人的主观优先级、不可预算);对着**机器自己**("我该拿这条怎么办")它可解、且**可从轨迹学习**(见附录 A 演化)。

## 15. 工作区 VFS(文档-库-文件夹)

一会话一个 Mirage Workspace,统一挂三类源(满足 G4):

| 挂载点 | 内容 | 模式 |
|---|---|---|
| `/` | 产物(manuscript/evidence/judgment_queue),DiskResource(workspace_root) | rw |
| `/db/<alias>` | 只读 Postgres(结构/抽样视图 + run_sql 通道) | read |
| `/corpus` | 参考文档 / md / txt | read |
| `/skills` | 功能 SKILL.md | read |

"文档-数据库-文件夹"在同一 VFS 各司其职;产物落盘即 **workspace-as-state**(agent read-from-artifact 再汇报)。

## 16. 模型切换

- `llm.py` 的 `provider:model`(anthropic/deepseek/…);DeepSeek 走 OpenAI 兼容端点。
- 会话级默认模型 + 预留按步切换(廉价子 agent 用低成本档,服务 G3 递归派生)。

## 17. 分层记忆(先设计)

> **决策 9(三层统一接口)**:把现有三套记忆收成统一的 **读 / 写** 接口,平台作为服务提供;功能按需用。

| 层 | 落点 | 语义 |
|---|---|---|
| 短期 | checkpointer 线程态 | 本轮对话,自动随线程持久 |
| 工作 | workspace VFS | 本任务产物,workspace-as-state |
| 长期 | 索引(bge-m3 / CorpusService) | 跨任务,需检索召回 |

**必须先想清的两点(否则记忆服务不成立)**:
1. **两种 compact 不互踩**(见 §19)。
2. **跨会话长期记忆**:现有记忆多死在单 workspace;是否要一层跨会话存活(类 Claude Code memory)——**先设计接口,后建**(§26)。

> 跨层"巩固/提升"(工作→长期沉淀)涉及功能内部与将来演化,移 [附录 A]。

## 18. 网络

- `web.py`:Jina/Tavily 搜索 + 抓取,`enable_web` 开关;缺 key 静默跳过。作为可注入工具集。

## 19. 自动 compact

- 用 deepagents 内建 summarization middleware(语义连续压会话尾)。

> **决策 10(compact 让位 workspace-as-state)**:summarization 与 workspace-as-state 不能双压互踩(`architecture.md` §17/支线 C)。规则:**以 workspace-as-state 为单一真相,会话尾可被 summarization 压缩;凡已落盘的产物/证据不依赖对话历史保留**(功能汇报前 read-from-artifact)。这样压掉对话尾不丢真相。细化待 spike 验。

## 20. sandbox / 安全(轻)

> 本服务是 §12 权限四围栏的第 3 道(sandbox);policy(第 2 道)见 §18。

- 现有:`allow_exec=False`(挡 execute 旁路读 DSN)、只读挂载、MetricStore 只读+白名单、run_sql 只读池。
- 平台层把这些表达为**会话装配参数**(sandbox 配置),统一入口。
- 三层 policy / enforcement / 真隔离 sandbox 是治理深化,**留将来**(第二消费者:多用户/不可信 plugin)。

---

# 第五部分 · 装配

## 21. SessionSpec 与装配流程

```python
class SessionSpec(BaseModel):
    session_id: str
    workspace_root: str
    units: list[str] = []                  # 挂哪些功能单位(名)
    plugins: list[str] = []                # 挂哪些 plugin(领域)
    model: str = "deepseek:deepseek-chat"
    db_specs: list[tuple[str, str]] = []   # (alias, dsn)
    corpus_dir: str | None = None
    enable_web: bool = False
    title: str = ""
    created: str                           # 外部注入时间戳
```

装配流程:
1. 扫描 `plugins` → 注册其 `provides` 到注册表(§7/§11)。
2. 解析 `units`:从注册表取 manifest + 工厂;`composes` 递归并入(§10)。
3. 校验 `resources` 可满足(DSN env、corpus 路径)。
4. 建平台服务:workspace(挂三类源)、checkpointer、记忆后端、(可选)web。
5. 收集工具 + prompt 片段 + closers,调引擎(§22)。
6. 写 `.session.json`(§14)。

## 22. 引擎绑定(按 execution_mode 三路)

- **autonomous / guarded**:工具 + prompt(+ guarded 的强制工序 / 有界 fanout)→ `create_deep_agent(model, backend, tools, middleware, checkpointer)` → deepagents on langgraph 默认循环。**绝大多数功能走这条。**
- **scripted**:该 workflow 的 `graph_factory` 产一张私有 langgraph 子图,作为功能被调用(§12)。
- **langgraph 始终是底层引擎**,出现在:① 默认循环(经 deepagents);② scripted 子图。不被替换。

---

# 第六部分 · 落地

## 23. 与 §13 的映射与缺口

| §13 现状 | 本文目标 | 动作 |
|---|---|---|
| `CAPABILITY_TOOLSETS` + `core/workflow.py` 两套 | 单一 `UnitRegistry` + `UnitManifest`(§6/§7) | **统一**(升级,非另起) |
| 功能 = 返回工具列表 | 统一功能契约(§6) | 补 manifest 声明层 |
| `list_skills` 看 `/skills` 目录 | 可见=已挂载(§8) | **修挂载漏** |
| `graph_factory` 占位 | 重型 workflow 承载(§12) | **接通** |
| checkpointer/VFS/索引三套记忆 | 三层统一接口(§17) | 收口 |
| plugin = outline/datasource/style | plugin 作 provider(§11) | 加 `provides` 声明 |
| build_chat_session(capabilities=[...]) | build(SessionSpec)(§21) | 扩 spec |

## 24. 构建次序与闸门

| 步 | 内容 | 优先 |
|---|---|---|
| **P0 功能契约 + 注册表** | `UnitManifest` + `UnitRegistry`,统一两套(§6/§7) | 先做(其余都挂在它上) |
| **P0 挂载修漏** | 可见=已挂载(§8) | 先做(已知 bug) |
| **P1 装配 + SessionSpec** | `build(SessionSpec)`,组合/资源/closers(§21) | 紧随 |
| **P1 执行模式三档** | autonomous / guarded / scripted;接通 `graph_factory`;平台拒绝裸自主跑强约束(§12) | 紧随(G11) |
| **P2 分层记忆** | 三层统一接口 + compact 让位(§17/§19) | 设计先行 |
| **P2 plugin provider** | `provides` 注册/派生(§11) | 紧随 |

**两条闸门**(`architecture.md` §22 纪律 9):
1. **第二消费者**:无第二消费者不构建(可先设计)。三层 policy、自动 dispatch、跨会话记忆均卡此。
2. **设计 ≠ 构建**:整张图先设计全,构建从 P0 起增量。

## 25. 里程碑

- **M1**:`UnitManifest`/`UnitRegistry` + 把现有 grounded-write、metric-query 表达为 Unit;挂载修漏。单测:注册/挂载/可见一致。
- **M2**:`build(SessionSpec)` 装配 + 组合 + 资源懒建 + closers;`cli` 对接。端到端:挂多功能、续跑。
- **M3**:重型 workflow(`graph_factory`)接通,deepresearch 作首个重型实例。
- **M4**:分层记忆统一接口 + compact 让位规则,spike 验。
- **M5**:plugin `provides` 领域注入/派生;cropland 作首个 provider。

## 26. 开放问题

1. **领域派生的覆盖语义**:目前用"注册表同名 plugin 版优先"。若出现复杂覆盖(只改一部分),再议是否需要更细机制(暂不预建)。
2. **跨会话长期记忆**:接口先设计,后端(类 Claude Code memory)待定。
3. **compact 让位规则**未 spike 验(§19)。
4. **自动 dispatch**:当前靠提示约定 `/功能 @plugin`;是否需要确定性路由层,待第二消费者。
5. **deepagents middleware 注入点**:轻型路用到的 middleware 钩子,以 0.6.7 实测为准。
6. **重型与轻型功能在同一会话共存**的资源/线程隔离,M3 验证。
7. **guarded 模式的"强制工序集"** 与"平台拒绝裸自主跑强约束"的判定规则待定义(§12);guarded 的具体护栏内容部分依赖功能内部(附录 A 的工序),需协同。

---

# 附录

## 附录 A · 将来层:让功能可演化(工序 / 深度 / 演化)

> **本附录不在平台主线**。它回答的是**功能内部如何实现质量与可演化**,与平台正交,功能需要时再展开。完整推演见本文 v0.2(git 历史)。要点存档:

- **功能内部可拆成"工序(processor)"**:挂在 agent 循环固定卡点(hook)上的确定性中间步骤(= deepagents middleware)。把质量机器(number_check / 保真 / 判断队列)从工具实现里抽成具名工序 → 可见、可强制、可复用、可被自动替换。
- **深度即契约**:产出"人类交付物"的功能,其评估/控制类工序不许空(装配期校验)——防"广度够、深度浅"。深度是**功能**的属性,平台只提供"声明并校验"的钩子,不内建具体深度逻辑(领域不同,深度不同)。
- **演化**:配置即数据(JSON)+ 替换代数(只插/换/删,保型,永远线性化,非自由 DAG)+ 确定性接受门(build/smoke + seesaw"不回归")。**只演化 harness 配置(非参数),不训模型**;奖励两半("没搞坏"由测试自动判,"变好"看人最终 engage / 认可了什么);现做**半自动**(机器提、自动挡坏、人拍板)。首个演化目标:**从轨迹学"机器自己的 triage"**——每个不确定项该自修 / 就地呈现 / 留置(决策 14;不是给人排队列)。
- **控制流三档**(承 `architecture.md` §16 控制阶梯):涌现(模型当场决定,默认)/ 工序(确定性、每轮跑,买"一定执行"的保证)/ langgraph 子图(买"模型不能负责的硬保证",最不灵活也最难演化)。**爬阶梯是为换保证,代价是灵活性 + 可演化性**。

**为何不进主线**:平台承载功能不需要先定这些;它们是功能成熟度与将来演化的事,且核心赌注未验(`architecture.md` §19.1、§21.8)。等平台稳、且有第二个深度交付功能后再立项。

## 附录 B · 术语表

| 术语 | 含义 |
|---|---|
| runtime / harness(平台) | 领域无关的对话平台:服务 + 注册 + 装配 |
| 功能单位(Unit) | 被承载的东西;kind = capability / workflow / plugin |
| UnitManifest | 功能的统一承载契约(声明 tools/prompt/resources/composes/provides/graph_factory) |
| 注册表(UnitRegistry) | 全部功能单位的单一登记处 |
| 挂载 / 可见 | 挂载=本会话已注入工具;可见=可被 list/launch(本文令二者一致) |
| 组合 | workflow 经 composes 并入若干 capability |
| provider(plugin) | plugin 经 provides 注册/派生领域功能 |
| 轻 / 重 workflow | 轻=组合走默认循环;重=私有 langgraph 子图(graph_factory) |
| workspace-as-state | 产物落 VFS 作单一真相,read-from-artifact 再汇报 |
| execution_mode / 自治档 | autonomous(全自主) / guarded(带护栏) / scripted(显式编排子图),功能声明,§12 |
| 权限四围栏 | 挂载集 / policy 门 / sandbox / 预算上限——自治的硬边界,§12 |
| 强约束任务 | 有硬要求(保证 / 不可逆 / 复现 / 恢复 / 限爆炸 / SLA)、不能信任纯涌现满足,§12 |
| 工序 / 深度 / 演化 | 功能内部实现与将来演化,见附录 A(不在平台主线) |
