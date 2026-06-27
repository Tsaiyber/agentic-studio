# P2 · PydanticAI 镜照 study（决策 B：借设计，不迁移）

> 2026-06-28 · 只读 study，喂"组合代数兑现"与 eval/durable 单点采纳决策。源：`../pydantic-ai`
> （codegraph 已索引）。配套 `absorption-plan.md` §2/P2、§3（已定 B）。

## 1. PydanticAI 的 capability 模型（实读源码）

- **`Capability`**（`capabilities/capability.py`）：一个对象打包 **instructions + tools + toolsets +
  description + id**。`get_instructions()/get_toolset()/get_description()` 暴露各部件；`@cap.tool` /
  `@cap.tool_plain` / `@cap.instructions` 装饰器注册。**`defer_loading=True`**：tools+instructions
  默认隐藏，模型经 `load_capability` 工具按需加载（要 `id`）——**内置的渐进式按需暴露**。
- **`AbstractCapability`**（`capabilities/abstract.py`）= **capability 与 middleware 的统一**：
  - **遵循 middleware 语义**：`CapabilityPosition`（outermost/innermost）+ `CapabilityOrdering`
    （`wraps`/`wrapped_by` 指 type 或 instance）→ `CombinedCapability` 构造时**拓扑排序**满足约束。
  - **全套生命周期钩子**：`wrap_run` / `wrap_node_run` / `wrap_model_request` / `wrap_tool_validate`
    / `wrap_tool_execute` / `wrap_output_validate` / `wrap_output_process`，+ `get_toolset` /
    `get_instructions` / `get_description` / `get_ordering` / native tools / model settings。
  - 每工具 `requires_approval`（HITL）。
- **`AbstractToolset` / `CombinedToolset` / `DynamicToolset`**：工具分组 + 动态解析的组合原语。
- **序列化**：持 function tool / callable description 的 capability **不可** YAML/JSON 往返
  （`get_serialization_name()→None`）；纯声明式的可（agent-spec）。

## 2. 与我们 unit 模型的对照（`core/unit.py` + `workflows/chat_runtime.build_capability_tools`）

| 维度 | 我们 | PydanticAI |
|---|---|---|
| 单位 | `UnitManifest`(可序列化声明) **+** 工厂(Callable,另处) **分离** | `Capability` 一个对象**兼**声明与活体(tools/instructions/hooks) |
| 能力含什么 | tools[]名 + prompt_fragment + resources（活体工具靠工厂产） | tools + toolsets + instructions + **生命周期钩子** + model 设置 |
| 组合 | `composes`[]（workflow 列能力名）；**无 ordering/钩子组合** | **middleware 语义 + ordering(wraps/拓扑排序)** = 组合在代码里成立 |
| 可见性 | launch_skill 门控（挂载=可见，决策5） | **`defer_loading` + load_capability**（每能力声明、模型驱动加载） |
| 横切关注点 | Mirage/审闸/软中断=**手写包装**（非能力的一部分） | 都是 capability 的 `wrap_*` 钩子（统一） |

**关键判断**：我们 [[architecture-spine]] 的"组合代数"目前纸面 > 实现；PydanticAI 给出了**它的成熟兑现形态**
——**capability = 可组合的 middleware 单元 + 声明式 ordering**（`wraps`/`wrapped_by` + 拓扑排序就是
"组合"在代码里的样子，不是抽象闭包）。这印证了我上一轮的判断（"该让代数长得像可组合 middleware/单元"）。

## 3. 借形建议（决策 B：渐进重构，不迁移；加法可回退）

按收益/风险排，**不动 deepagents 引擎核心**，先在我们的 unit 层吸收"形"：

1. **能力自带 prompt + （可选）钩子**（中等收益，低风险）：让工厂从"只返工具列表"升级为返回一个
   `CapabilityBundle{tools, prompt_fragment, hooks?}`。现在 prompt_fragment 在 manifest、工具在工厂、
   横切在引擎手写——三处散。聚成"一个能力一处"更接近 PydanticAI/我们代数的初衷。**先只加 prompt 聚合**，
   钩子留待真有 ≥2 个能力需要时再上（避免过度抽象）。
2. **ordering 显式化**（高收益—这才是"代数"，中风险）：给 `UnitManifest` 加可选 `wraps`/`position`
   声明；装配时按约束**拓扑排序** middleware/能力顺序（我们已踩过 AG-UI 多工具顺序坑，顺序本就重要）。
   这是把"组合代数"从信念变战果最直接的一步——**先用我们已有的 SoftInterrupt/Approval 两个做 PoC**。
3. **`defer_loading` 概念**（中收益，低风险）：把能力可见性不变量升级——能力可声明"默认隐藏、按需加载"，
   对标 PydanticAI 的 load_capability / Yuxi 的读 SKILL.md 激活。我们 launch_skill 已是雏形，借其"每能力
   声明 + 模型驱动"的形。
4. **toolset 分组**（低优先）：现 flat tool 列表够用，能力多了再引分组原语。

> 红线（§3）：以上都是 unit 层"加法"，不替换 deepagents harness；任何引入独立可关、可回退。

## 4. eval / durable 单点采纳评估（决策 B 的"可选组件"）

- **`pydantic_evals`（独立包）→ 推荐单点引入**：系统化回归我们的护城河指标（数字护栏命中率、确定性 0 方差、
  PCN verified 比例），呼应 [[validation-experiments]]。它不绑 PydanticAI 引擎、可独立装、低风险。**P0 之后值得接**。
- **durable（DBOS/Temporal 集成）→ 并入 P3**：PydanticAI 原生集成 DBOS；但我们 P3 已定"借 DBOS 语义、
  在 SQLite 上做、不引 Postgres"。所以**不经 PydanticAI 引durable**，直接看 `../dbos-transact-py` 语义即可。

## 5. 不取（防 cargo-cult / 形态冲突）

- **整体迁到 PydanticAI 引擎**（= 方案 C，已否）：会弃 deepagents 已验证投入 + 受其路线约束。
- 其 spec(YAML/JSON 定义 agent) / 多 provider 目录 / Logfire 绑定：暂无需求。

## 6. 结论 → 下一步

- **认知收获**：我们的组合代数**方向对、但欠"ordering + 钩子"的代码兑现**；PydanticAI 给了范本。
- **可落地**：①`pydantic_evals` 单点引入（护城河回归）②unit 层 ordering 显式化 PoC（拓扑排序 SoftInterrupt/
  Approval）③能力自带 prompt 聚合。三者皆"加法、不动引擎核心"，符合决策 B。
- 这些进 `roadmap.md`；P2 study 本身（只读+对照+建议）到此完成。
