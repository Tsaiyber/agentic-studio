# 参考吸收计划 (Absorption Plan)

> 2026-06-28 · 分支 `feat/desktop-app` · 承接「对标 Yuxi → 定需求 → 调研克隆 5 参考」之后的落地规划。
> 配套：`roadmap.md`(总待建)、`validation-experiments.md`(护城河实证)、`architecture.md`(双轴脊柱)。

## 0. 判断坐标（先对齐哲学，再谈吸收）

- **北极星**：把「可操作复杂度上限」做高（专家深做一件难事，人是飞行员）。
- **已兑现护城河**：确定性可信交付（数字护栏 + 确定性出图 + 声明式图表），由 `validation-experiments` 实证（"Codex 差距=计算/复现/落地"）。
- **待兑现赌注**：组合代数（tool⊂cap⊂workflow × 声明↔涌现 × swarm）—— 目前纸面 > 实现。
- **吸收原则**：只收**符合上述哲学**的；警惕①重造轮子 ②与"单机 exe 下载即用"形态冲突 ③cargo-cult 平台特性。

读过的参考（近期）：`../{pcn, pydantic-ai, letta, dbos-transact-py, MiniCheck}`（本轮）+ 早前已**兑现**的 `SmartCrop/deepresearch`(→render_chart)、`ag-ui`(→协议)。Yuxi 已弃用（质量存疑）。

---

## 1. 哪些符合我们的哲学（按"多符合 × 多有效"排）

| 参考 | 符合点 | 判定 |
|---|---|---|
| **PCN** | 直击护城河：数字=claim 绑定 token，**渲染层逐数对源机检 + fail-closed**。是我们 `number_check` 的形式化+实现 | ⭐ 最对位，先吸收 |
| **PydanticAI** | 独立收敛出和我们一样的 **capability=可组合单元** 模型 + Harness + AG-UI + HITL + durable | ⭐ 思路最像；但触发 build-vs-adopt 战略分叉（见 §3） |
| **deepagents `SummarizationMiddleware` / letta** | 上下文当一等资源（压缩/驱逐/分级内存）。补我们最大的工程债 | 必修债，低成本 |
| **DBOS** | 持久化 run 语义（每步检查点 + 可查询/暂停/恢复/从某步重启） | 借**语义**、不借 Postgres（形态冲突） |
| **MiniCheck** | 文本 claim 对源核验（小模型达 GPT-4） | 依赖 deferred 的非结构化 grounding，**later** |

**不吸收**（形态/方向不符）：多租户、容器沙盒、向量 KB + 知识图谱（[[fulltext-formula-path-decision]] deferred）、Postgres 强依赖。

---

## 2. 改进项（planning：来源 → 现状 → 改法 → 验收 → 工时/风险）

### P0 · PCN 数字护栏升级 —— 加深护城河【先做】
- **来源**：`../pcn/python/pcn-core`（`compare.py` ~130 行纯 Python，MIT+WB rider）。
- **现状**：`number_check` 仅"拦编造"；确定性图表数据直出（不经 LLM），但**正文叙述里的数字**（如"下游占 83.0%"）仍是 LLM 写的、未机检。
- **改法**：
  1. vendor `compare_by_policy` + `Claim/Policy` 进引擎（如 `agentic_studio/grounding/pcn.py`），配单测对 MetricStore 真值跑通（exact/rounded/tolerance/percent）。
  2. grounded-write / render_chart 产出时，把**每个显示数**绑到源 claim（value + 维度，本就有真值）。
  3. 核验 + 渲染标记：前端 React 借 `@pcn-js/ui` 的 verified/pending 组件（或自绘 ✓/⚠），未核验默认 unverified。
- **验收**：一份简报里每个数都有 verified/unverified 标记；故意改错一个数 → 标 unverified；单测覆盖各 policy。
- **工时/风险**：中。风险低（核验器小、纯函数）；难点在"叙述数字 ↔ claim"的绑定设计（可先覆盖图表/表格的数，再扩到正文）。

### P1 · 上下文管理 —— 必修工程债【成本最低，治长任务膨胀】
- **来源**：deepagents 自带 `SummarizationMiddleware` + filesystem 大结果驱逐（Yuxi 同栈用法）；letta 给设计思路。
- **现状**：无自动压缩、无大 tool result 卸载 → 长任务（几十次 run_python + 多图）context 必膨胀。
- **改法**：
  1. 查 `infra/deepagents_engine.py` 如何建 agent、能否挂 middleware。
  2. 挂 `SummarizationMiddleware`（token 阈值触发、留最近 N 条）+ 大 tool result 驱逐到 VFS。
  3. letta 的"可编辑 core memory"更重，**先不做**。
- **验收**：构造超阈值长会话，context 稳定不爆；大工具输出落 VFS 不进 prompt。
- **工时/风险**：低-中（多为配置/接线）。风险低。

### P2 · 组合代数兑现 —— 了断赌注（PydanticAI 镜照）【先 study，不迁移】
- **来源**：`../pydantic-ai`（`capabilities`/`harness`）。
- **现状**：unit 注册表 + 工厂注入工具能跑，但代数（闭包/不变量）纸面 > 实现（`architecture.md` 脊柱）。
- **改法**：
  1. 读 PydanticAI 的 capability/harness 源码，逐条对照我们的 `core/unit.py` + `build_capability_tools`。
  2. 用它压测我们的模型：把 capability 重构成"更像可组合单元"（带 hooks/instructions/model 设置），先在代码兑现组合、再谈代数。
  3. **整体是否迁到 PydanticAI = §3 战略决策**，本项只做对齐重构、不迁移。
- **验收**：≥2 个真实能力以"干净可组合单元"重写并通过；能清楚说出我们的单元 vs PydanticAI capability 的异同。
- **工时/风险**：中。风险=可能发现"该迁移"（见 §3）。

### P3 · swarm 持久化可控 run —— 借 DBOS 语义【中期】
- **来源**：`../dbos-transact-py`（workflow/step + 可编程 run 管理）。
- **现状**：swarm 偏内存态；[[multi-agent-swarm]] 剩 P3 + server 接线未完。
- **改法**：在已有 **SQLite checkpoint** 上实现轻量"durable run"：run 记录表 + 每步检查点 + 取消/续跑/从某步重启 API + 前端可观测。**不引入 Postgres**。
- **验收**：长 swarm 跑中可取消、崩溃后可从上一步续跑、前端可见各子 run 状态。
- **工时/风险**：中-高。先等 P0/P1。

### Later · MiniCheck 文本 claim 核验
- 当启动非结构化 grounding（[[fulltext-formula-path-decision]]）时再上：用 Flan-T5-Large(770M) 对简报句子做对源核验。需模型下载 + 语料当 grounding docs。现阶段 PCN（数值）更对症。

---

## 3. 战略分叉（需拍板）—— PydanticAI build-vs-adopt

PydanticAI 对齐到"几乎是我们但更成熟"的程度，逼出一个绕不开的决定：

- **A. 继续手搓**（deepagents 引擎 + 自建 unit/AG-UI/HITL）。保留完全控制 + 已有投入；代价=持续重造 PydanticAI 已有的（durable/HITL/capability/AG-UI），工程债自背。
- **B. 部分采纳**（保留引擎，借其 capability/harness 设计 + 可能用它的 durable/eval）。折中：吸收成熟设计，不伤筋动骨。**默认推荐**。
- **C. 整体迁移**到 PydanticAI（capability/harness/durable/HITL/AG-UI 内建，省大量手搓；deepagents 中间件多可平移）。代价=迁移成本 + 学习曲线 + 受其路线约束；收益=站在成熟底座、专注护城河。

**建议**：先做 P0（护城河，与底座无关，稳赚）+ P1（必修债）；**同时**用 P2 的 study 收集证据，再在 A/B/C 间拍板。不要在没读透 PydanticAI capability 源码前迁移。

---

## 4. 不做（防 cargo-cult，明确划线）

多租户、容器 sandbox-provisioner、向量库 + 知识图谱（RAG/KG）、异步 worker 集群、Postgres 强依赖——服务"平台/多租户"问题，不服务我们"单机专家工具 + 确定性交付"。真需要非结构化 grounding 时，再按 [[fulltext-formula-path-decision]] 单独评估。

---

## 5. 建议执行顺序

1. **P0 PCN 数字护栏**（护城河、增量小、与战略无关）→ 立刻可做。
2. **P1 上下文管理**（治长任务痛点、成本最低）→ 与 P0 并行。
3. **P2 PydanticAI 镜照 study** → 喂 §3 决策。
4. 拍板 §3（A/B/C）。
5. **P3 swarm 持久化 run**。
6. Later：MiniCheck / 非结构化 grounding。
