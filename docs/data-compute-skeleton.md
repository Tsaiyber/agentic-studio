# 设计：数据计算骨架（B1）+ 受控计算 sandbox + 计算 grounding

状态：设计中（2026-07-07）。依据见 [architecture.md](architecture.md)（不变量 4：grounding 为交付级、
不同骨架不同形态）、[platform.md](platform.md)（§1 骨架×领域、§8 权限围栏）、[roadmap.md](roadmap.md) B1/B2。
本文回答：平台的**第二个 workflow 骨架**长什么样，以及它需要的新基建。

---

## 1. 为什么要第二个骨架

平台号称「骨架×领域」通用（同一 runtime 承载多种 workflow 骨架），但目前只落地了**写作骨架**
（grounded-write）。只有一个骨架，通用性未证、刚拆出的 building-block 原语复用价值未兑现。
**数据计算骨架**是第二个骨架，它：
- 证明平台通用（骨架可复数）；
- **复用**已拆的 building-block（research-loop 了解数据、writing-microloop 组织输出），把「可复用」从纸面变实证；
- 引入 grounding 的第二形态：**计算 grounding**（结果⊆计算⊆输入、可复现、构造即有据），对照写作骨架的保真 grounding。

首个领域：水库库容计算（reservoir capacity）——有明确输入（水位-面积/容积曲线、DEM）、明确公式、可复现结果。

> **[SUPERSEDED 2026-07-07]** 下面 §2 把骨架框成「research-loop 了解数据 → … → writing-microloop
> 组织输出」，这个框法**不对**。真正的骨架不是"研究→写作"的变体，而是 **agent 用工具编排复杂计算**，
> 且核心难点是**异步长任务**（中间某些处理跑几十分钟）。新框法见 §7。§2–§4 关于 sandbox 与
> 计算 grounding 的内容仍然成立。

## 2. 骨架五阶段（platform §1）

```
了解数据 → 组织数据 → 组织计算环境 → 计算 → 输出
   │          │            │           │        │
research-loop  provider    ComputeSandbox  纯计算   writing-microloop
(复用)         取数落盘      (新基建)       (plugin/agent 供公式/代码)  (复用)
```

- **了解数据**：复用 `research-loop`（或 DB schema 探索）——搞清有哪些输入、粒度、覆盖。
- **组织数据**：经 provider / MetricStore 安全取数，把输入**落盘**到 `compute/inputs/`（确定性、可审计）。
- **组织计算环境**：`ComputeSandbox`（下节）——隔离 venv、**擦净 env**（无 DSN/密钥）、只读 inputs。
- **计算**：在 sandbox 里跑**纯计算**代码（plugin 声明的公式，或 agent 生成的计算脚本），产出 `compute/outputs/`。
- **输出**：复用 `writing-microloop` 把结果组织成交付物；数字经 number_check 对齐计算输出。

## 3. 受控计算 sandbox（新基建，权限围栏第 3 道）

**与 `python-exec` 的关键区别**：`python-exec`（`allow_exec` 路径）在会话 venv 跑脚本，**能读 `.env`
里的 DSN/API key** → 可绕过安全取数中介。数据计算骨架要跑 agent 供的计算代码，但**绝不能让它拿到密钥或
把数据外传**。故引入 `ComputeSandbox`：

**已实现的隔离（本机可强制）**：
- **擦净子进程 env**：只透传最小必要（`PATH`/`SYSTEMROOT`/`TEMP` 等），**剥掉一切密钥类变量**
  （`*_API_KEY` / `*_DSN` / `*_TOKEN` / `*_SECRET` / `ANTHROPIC_*` / `DEEPSEEK_*` / `OPENAI_*` 等）。
  即便计算代码试图联网外传，也**无凭据可用**、无 DSN 可连。
- **工作目录限定**：`cwd = compute/`，输入只在 `compute/inputs/`（只读语义）、输出只落 `compute/outputs/`。
- **超时 + 输出上限**：防失控。

**诚实边界（需更重方案）**：真正的**网络隔离**（禁一切 socket）在无容器/OS-sandbox 时本机做不到硬隔离
——env 擦净消除了「带凭据外传」这一主要风险，但裸网络调用仍物理可行。硬网络隔离留待容器化（roadmap）。
这是明确记录的残留，不假装已解决。

落点：`infra/compute.py::ComputeSandbox`。

## 4. 计算 grounding（B2）：结果 ⊆ 计算 ⊆ 输入

每次计算产出一份**溯源清单** `compute/manifest.json`，把 number_check「构造即有据」的哲学扩展到计算：
- **输入**：inputs 各文件的 sha256（数据当时是什么）。
- **计算**：代码全文 + 其 sha256（用什么算的）。
- **环境**：python 版本 + 已装依赖（在什么环境算的）。
- **结果**：outputs 各文件的 sha256 + stdout。
- **可复现**：同输入 + 同代码 + 同环境 → 同结果；清单让第三方可复核「这个数是怎么来的」。

## 5. 落地计划（增量）

- **P0（本次）**：`ComputeSandbox`（env 擦净 + 限定目录 + 溯源清单）+ `compute` 能力（`run_compute` 工具）+ 单测
  （含**断言密钥 env 不可见**）。这是最distinctive、安全相关、可测的核心。
- **P1（最小已落地）**：`workflows/data_compute.py::run_compute_brief` —— 组织数据→受控计算→
  **确定性** grounded 输出（结果/溯源装配成 manuscript.md，数字全来自 `compute/outputs`、不经 LLM），
  端到端单测（含失败态）。仍待：了解数据阶段接 research-loop、LLM 组织输出接 writing-microloop、
  首个领域 plugin（水库库容）+ 注册为 scripted workflow + CLI 入口。
- **P2**：`compute` grounding 与写作骨架 number_check 打通（输出数字对齐计算清单）。

本次交付 P0 + P1 最小骨架。

---

## 7. 重构后的骨架：agent 编排的异步计算（2026-07-07）

§2 的框法被推翻。数据计算骨架的本质不是"研究→写作"的另一个实例，而是：

> **agent 用工具编排复杂计算**。难点不在阶段划分，在于**异步长任务**——中间某些处理会跑很久。

同步执行是不可接受的：一个跑几十分钟的处理会把 agent 主循环、整个回合、SSE 流全部卡住；
而回合级取消只在**工具执行前**（点 C）检查，长工具一旦开跑就打不断；短超时则中间成果全丢。

### 7.1 三档设计（面向简单/中等/复杂计算）

| 档 | 形态 | 落点 |
|---|---|---|
| **简单** | 一次性纯计算，秒级 | `infra/compute.py::ComputeSandbox.run()`（同步，已有） |
| **中等** | 单个长作业（分钟~几十分钟） | `infra/compute_jobs.py::ComputeJobRunner`：提交即返回、状态落盘、可取消、超时自执行 |
| **复杂** | 多步计算图：多分支 / 循环 / 长链 | `core/compute_plan.py`（契约）+ `infra/compute_graph.py`（执行）：每步一个沙箱作业，**每步检查点** |

### 7.2 四个关键设计决定

1. **poll 驱动的确定性推进，不设常驻后台驱动线程。** `advance()` 每调一次把图推进一格（幂等），
   状态全部落盘。于是引擎重启后下一次轮询自然从检查点接上（架构纪律 4：工作区即状态），
   agent 提交后也可以先干别的、跨回合回来推进。

2. **检查点与 grounding 共用同一份指纹。** 每步记 `code_sha` + 上游产物的 `inputs_sha`。重跑时
   若某步上次成功、且代码与投放进来的上游产物指纹都没变，则跳过并复用其产物。这正是
   `manifest.json` 里已有的 sha256（B2），**不另造一套 checkpoint 状态**。

3. **分支与循环的判据必须是确定性谓词**（读某步 outputs 里某个 JSON 字段与阈值比较），
   **不能是 LLM 判断**。否则「同输入 + 同代码 + 同环境 → 同结果」不成立，计算 grounding 随之失效
   （架构纪律 7：硬约束以确定性控制实现，不依赖提示词）。声明式 plan 亦由此而来——分支/循环/
   重试的语义可复现、可检查点、可复核，而不是埋在一段自由代码里。

4. **超时自执行。** 包装脚本自带看门狗线程，到点自杀并写 `done.json`——不依赖有人来轮询。
   与 P0 的预算闸同一道理：闸必须自己合上，否则一个没人管的跑飞作业会永远烧 CPU。

### 7.3 诚实边界

- 终态的唯一真相是子进程写的 `done.json`（跨进程可靠）。进程消失却没写它（被外部杀 / 引擎重启
  带走子进程）→ 诚实报 `interrupted`，而不是继续骗人说 `running`。
- 网络硬隔离仍未解决（同 §3）：env 擦净消除了「带凭据外传」，裸网络调用仍物理可行。
- 图的**并行度无上限**：一次 `advance()` 会把所有 ready 的步骤同时起作业。步骤很多时需要加并发闸
  （与预算闸同源），当前未做。

### 7.4 平台意义

`data-compute` 已与 `grounded-writing` **并列注册为 workflow 骨架**（`kind=WORKFLOW`，
`execution_mode=GUARDED`），且共用 `number-check` 原语。至此「骨架×领域」的第二个样本成立——
「平台通用、building-block 可复用」从断言变成注册表里的结构事实（`test_platform_carries_two_workflow_skeletons`）。

两种 grounding 形态并存（不变量 4）：写作骨架＝保真（重读来源核对论断）；计算骨架＝可复现计算
（结果 ⊆ 计算 ⊆ 输入，构造即有据）。
