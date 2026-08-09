# 参考吸收计划 (Absorption Plan)

> 2026-06-28 · 分支 `feat/desktop-app` · 承接「对标最新实现 → 定需求 → 调研克隆 5 参考」之后的落地规划。
> 配套：`roadmap.md`(总待建)、`validation-experiments.md`(护城河实证)、`architecture.md`(双轴脊柱)。
>
> **2026-08-09 更新**：UI 线（桌面壳 / 前端 / 引擎 HTTP API / AG-UI 接线）已整体移除。
> 本文中涉及「前端渲染层」「server 接线」的落点已失效，相关项按纯 CLI 形态重新界定。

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
| **PydanticAI** | 独立收敛出和我们一样的 **capability=可组合单元** 模型 + Harness + AG-UI + HITL + durable | ⭐ 思路最像；战略**已定 B·部分采纳**（借设计+单点 eval/durable，不迁移；见 §3） |
| **deepagents `SummarizationMiddleware` / letta** | 上下文当一等资源（压缩/驱逐/分级内存） | ✅ **已核实 deepagents 默认就有**（自适应压缩+tool-args 截断），P1 降级为"按需 tune"（见 §2/P1） |
| **DBOS** | 持久化 run 语义（每步检查点 + 可查询/暂停/恢复/从某步重启） | 借**语义**、不借 Postgres（形态冲突） |
| **MiniCheck** | 文本 claim 对源核验（小模型达 GPT-4） | 依赖 deferred 的非结构化 grounding，**later** |

**不吸收**（形态/方向不符）：多租户、容器沙盒、向量 KB + 知识图谱（[[fulltext-formula-path-decision]] deferred）、Postgres 强依赖。

---

## 2. 改进项（planning：来源 → 现状 → 改法 → 验收 → 工时/风险）

### P0 · PCN 数字护栏升级 —— 加深护城河【✅ 核心完成 2026-06-28，全量 165 测试绿】
- **来源**：`../pcn/python/pcn-core`（`compare.py` ~130 行纯 Python，MIT+WB rider）。
- **已落地**：
  1. ✅ vendor → `agentic_studio/grounding/pcn.py`（`compare_by_policy`/`verify_number`/`matches_any`
     + `Claim/Policy`，9 策略），8 单测覆盖各 policy。
  2. ✅ 表现层 `mark_numbers`（compose.py）：逐数返回 `(token, 句, verified)`，fail-closed；
     `number_check` 收敛成其 unverified 子集（**严格口径不变**：四舍五入/编造照抓）。
  3. ✅ `section_pass` 报告 `numbers_verified/total`；简报顶部 `_verification_line` 出
     **"🔢 数字核验(PCN)：N/M 已对源机检；K 未通过(见判断队列)"** 徽章（纯 markdown，DataPanel 现渲）。
- **剩余（polish，单独增量）**：
  - **逐数 ✓/⚠ 行内标记**：应在**前端 React 渲染层**做（react-markdown 包数字 span + 从 judgment_queue
    交叉比对），**不污染源 markdown**（不在后端改写正文，避免 "21"↔"2021" 误伤）。借 `@pcn-js/ui` 组件。
  - **绑具体源 claim**：现按"本节证据数字集"核（合理），升级为绑到 MetricStore 单条 claim(value+维度)
    需 grounded-write 数据流改造，**收益边际、降级 deferred**。
- **当前口径**：数字护栏=结构化数值机检（render_chart 图数本就确定性产出、无需）；交付物已带可见证明。

### P1 · 上下文管理 —— ✅ 已由 deepagents 默认覆盖（2026-06-28 核实，计划修正）
- **核实结果（推翻原判断）**：`create_deep_agent` **默认就挂** `SummarizationMiddleware`——`trigger`
  按模型上下文窗口 **fraction 0.85 自适应**（兜底 `tokens 170k`）、`keep` + **tool-args 截断**（大工具
  结果也已处理）。即"自动压缩 + 大结果处理"两块**本就有**；原计划"我们几乎为零"判断**有误**。
- **结论**：P1 主体**无需新建**。引擎 middleware 只加软中断/审闸即可（**勿再挂 Summarization**，同名会
  触发 langchain "duplicate middleware" 报错——已在 `deepagents_engine.py` 注释标明，防再踩）。
- **剩余（可选·降级 deferred）**：若某模型默认阈值不合适需 tune `trigger/keep`——create_deep_agent 顶层
  不暴露，要走 deepagents harness profile 的 `excluded_middleware` 丢默认 + 挂自定义。默认已自适应，**观察到
  具体问题再做**。letta 的"可编辑 core memory"更重，不做。

### P2 · 组合代数兑现 —— 了断赌注（PydanticAI 镜照）【✅ study 完成 2026-06-28 → `p2-pydantic-ai-study.md`】
- **study 结论**：PydanticAI `AbstractCapability` **把 capability 与 middleware 统一**了——capability
  遵循 middleware 语义（`CapabilityPosition` + `CapabilityOrdering.wraps/wrapped_by` + 拓扑排序）+ 全套
  生命周期钩子 + tools/instructions/toolsets + `defer_loading`。**即"组合代数"在代码里的正确兑现形态 =
  可组合 middleware 单元 + 声明式 ordering**（不是抽象闭包）。我们方向对、欠"ordering + 钩子"的代码兑现。
- **借形建议（决策 B；加法、不动引擎核心）**：①能力自带 prompt 聚合 ②**ordering 显式化 PoC**（manifest 加
  `wraps/position` + 拓扑排序，先用 SoftInterrupt/Approval 两个做）——这是"代数变战果"最直接一步 ③`defer_loading`
  概念升级可见性。**但**：现 middleware 仅 2 个、手排即可，**ordering 机制属"有 ≥2-3 个需排序的能力时再上"
  ——现在建=过度抽象**（守我们自己的反过度抽象纪律）。
- **eval/durable 单点采纳**：`pydantic_evals` 与我们已有 `agentic_studio/eval/` 重叠，**不引**；durable 并入 P3
  （借 DBOS 语义、不经 PydanticAI）。
- **结论**：study（只读+对照+建议）**完成**；refactor 项按纪律**择机**（非现在），不算未完工。

### P3 · swarm 持久化可控 run —— 借 DBOS 语义【中期】
- **来源**：`../dbos-transact-py`（workflow/step + 可编程 run 管理）。
- **现状**：swarm 偏内存态；[[multi-agent-swarm]] 剩 P3 + server 接线未完。
- **改法**：在已有 **SQLite checkpoint** 上实现轻量"durable run"：run 记录表 + 每步检查点 + 取消/续跑/从某步重启 API + 前端可观测。**不引入 Postgres**。
- **验收**：长 swarm 跑中可取消、崩溃后可从上一步续跑、前端可见各子 run 状态。
- **工时/风险**：中-高。先等 P0/P1。

### Later · MiniCheck 文本 claim 核验
- 当启动非结构化 grounding（[[fulltext-formula-path-decision]]）时再上：用 Flan-T5-Large(770M) 对简报句子做对源核验。需模型下载 + 语料当 grounding docs。现阶段 PCN（数值）更对症。

---

## 3. 战略决策（已定 2026-06-28：**B 部分采纳**）—— PydanticAI build-vs-adopt

PydanticAI 对齐到"几乎是我们但更成熟"，曾在三者间权衡：
- A. 继续手搓——自背重造 durable/HITL/capability/AG-UI 的工程债。
- **B. 部分采纳【已选】**——保留 deepagents 引擎与现有架构，**借其 capability/harness 设计** + 按需单点采纳其 **durable/eval** 组件。吸收成熟设计，不伤筋动骨、不被其路线绑架。
- C. 整体迁移——省手搓但迁移成本高 + 受其约束。

**B 的落地边界（采纳=加法、可回退；不动引擎核心）**：
- **保留不换**：deepagents 引擎、unit 注册表、Mirage VFS、确定性出图链路。**不**用 PydanticAI 的 Agent harness 取代 deepagents。
- **借设计（落在 P2）**：读 PydanticAI `capabilities`/`harness` 源码，把我们的 capability 重构成"更干净的可组合单元"（带 hooks/instructions/model 设置）——**借形不照搬代码**。
- **可单点采纳的组件**：①其 **eval**（系统化回归我们的护城河指标，呼应 `validation-experiments`）；②**durable** 语义参考——但 durable 仍按 P3「借语义、不引 Postgres」在我们 SQLite 上实现。
- **红线**：不为"对齐 PydanticAI"而改动引擎核心；任何引入须独立可关、可回退。

**执行**：P0（护城河，与底座无关）+ P1（必修债）先行；P2 按 B 做「镜照重构 unit + 评估其 eval/durable 是否单点引入」。

---

## 4. 不做（防 cargo-cult，明确划线）

多租户、容器 sandbox-provisioner、向量库 + 知识图谱（RAG/KG）、异步 worker 集群、Postgres 强依赖——服务"平台/多租户"问题，不服务我们"单机专家工具 + 确定性交付"。真需要非结构化 grounding 时，再按 [[fulltext-formula-path-decision]] 单独评估。

---

## 5. 建议执行顺序

1. **P0 PCN 数字护栏** → ✅ **核心完成**（核验器 + `mark_numbers` + 章节指标 + 简报徽章，165 测试绿）；
   逐数行内 ✓/⚠（前端渲染层）+ 绑具体 claim 为 polish/deferred（见 §2/P0）。
2. ~~P1 上下文管理~~ → ✅ **已由 deepagents 默认覆盖**（见 §2/P1），仅"按需 tune"deferred。
3. **P2 PydanticAI 镜照** → ✅ **study 完成**（`p2-pydantic-ai-study.md`）；refactor 项按反过度抽象纪律
   择机（现 middleware 仅 2 个、手排即可），不算未完。
4. **P3 swarm 持久化 run** ←【剩余唯一实质 build】借 DBOS 语义、SQLite 上做。体量中-高，
   建议单独聚焦 + 定范围。
5. Later：MiniCheck / 非结构化 grounding。
