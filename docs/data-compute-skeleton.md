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
