# 改造设计：grounded-write 拆解为 workflow + 可复用能力

状态：设计中（2026-07-06）。落点见 [engineering.md](engineering.md)，契约见 [platform.md](platform.md)，
不变量见 [architecture.md](architecture.md)。本文回答一个具体错配：**grounded-write 当前是单块能力，
而它本应是一个组合可复用能力的 workflow 骨架**。

---

## 1. 当前错配（as-built 的问题）

三处不一致，都指向同一个根因——**编排逻辑与可复用单元被压进了一个 capability 里**：

| 现状 | 问题 |
|---|---|
| `grounded-writing` 注册为 `kind=CAPABILITY`（`chat_runtime.py`），7 个 `gw_*` 工具 | 它其实是一整套编排（研究→写作→核验→装配→判断队列），不是一个原子能力 |
| `gw_generate` 工具内部直接调 `gb.run_brief` | 整条 workflow 硬编码在一个工具函数里，无法被别的骨架复用、无法替换某一段 |
| 研究子环 / 递归fanout / 写作微环 / number_check 只是 `infra/` 里的函数，被 `run_brief` 直接 import | **不是一等单位**：不在注册表、不可组合、不可被未来的数据计算骨架（B1）复用 |
| `grounded-write` 注册为 `kind=WORKFLOW` 但 `composes=["grounded-writing"]` | 空壳 workflow——把编排又委派回那个单块能力，workflow 层名存实亡 |

对照北极星与不变量：
- **不变量 9（能力可见性）**成立于 agent 层——agent 只见 `gw_*` 语义动作，看不到检索/核验微步。这一点**要保留**。
- 但**可复用性**在编排层缺失：`run_research_scope` / `research_fanout` / `write_section` / `number_check`
  锁死在 grounded-write 内部。未来第二个骨架（数据计算，B1）想复用研究子环或写作微环，只能复制粘贴。

---

## 2. 目标：三层语义精确化

### 2.1 capability 有两种角色（不是两种 kind）

`capability` = **可复用的组合单位 + 工厂**。它有两种角色，由 manifest 一个字段区分，而非新增 kind：

- **agent-facing（面向 agent 的能力）**：工厂产 **langchain 工具**，注入主 agent 循环，agent 直接调。
  例：`metric-query`、`plotting`、`python-exec`、`geoio`，以及 workflow 的驱动工具（`gw_*`）。
- **building-block（编排原语）**：工厂产 **编排 callable**（不是 agent 工具），供 **workflow 骨架**组合调用。
  例：`research-loop`、`recursive-fanout`、`writing-microloop`、`number-check`。

> **关键决策（守不变量 9）**：building-block 能力**不注入为 agent 工具**。研究子环、写作微环等是
> 「实现级编排步骤」，若升为 agent 可见 tool，会用检索/核验的微操作淹没 agent 上下文——正是不变量 9
> 禁止的。它们的「可复用」发生在**编排层**（workflow 骨架组合它们），不是 agent 层。这既满足
> 「独立可复用能力」的诉求，又不破坏「agent 只见能力级动作」。

### 2.2 workflow = 编排骨架，组合 capability

`workflow` 声明 `composes=[...]` 一组能力，把它们编排成一次交付。两类 workflow：

- **非 scripted（autonomous/guarded）**：workflow 的 `factory` 产 **agent-facing 驱动工具**（如 `gw_generate`），
  注入主循环；驱动工具内部**从注册表解析 building-block 原语并调用**（组合显式化）。grounded-write 属此类。
- **scripted**：workflow 的 `factory` 产**私有子图引擎**（`factory(spec)->SessionEngine`），固定拓扑（已支持，C1）。

关键：workflow 骨架里，「用哪个研究实现 / 哪个写作实现」是**组合点**——从 `composes` + 注册表解析，
而不是 `from infra.research.loop import ...` 写死。换研究实现 = 改 manifest 的 composes，不改骨架代码。

### 2.3 plugin = 领域 provider（不变）

plugin 提供 `outline.yaml`（大纲+证据规格+scope schema）/ `datasource.yaml` / `style.md`，
**填充 workflow 骨架**。已领域无关、可插拔（`scan_plugins` 扫目录即挂）。`targets=["grounded-write"]`
声明它适配哪个骨架。本次不改 plugin 契约。

### 2.4 一张图

```
主 agent 循环（薄 runtime sysprompt，领域无关）
  └─ 注入 agent-facing 能力工具：
       ├─ metric-query / plotting / python-exec / geoio   （叶子能力）
       └─ grounded-write 驱动工具  gw_generate / gw_revise / …   ← workflow 的 driver surface
             │  （workflow 骨架体，原 run_brief）
             │  从注册表按 composes 解析并调用 building-block 原语：
             ├─ research-loop        run_research_scope     ┐
             ├─ recursive-fanout     research_fanout        │ 领域无关、可复用
             ├─ writing-microloop    write_section          │ 编排原语（非 agent tool）
             └─ number-check         number_check/mark      ┘
                   ↑ 领域填充：plugin(outline/datasource/style)
```

---

## 3. 迁移计划（增量、每步可测、向后兼容）

已验证的 e2e 路径（`run_brief`、DB 取数、护栏）**不改行为**，只改「谁调谁、从哪解析」。

- **P1 注册表模型**（`core/unit.py`）：`UnitManifest` 增 `agent_facing: bool = True`。
  building-block 能力设 `False`。`build_capability_tools` 只对 agent-facing 能力注入工具；
  `resolve_units` 解析 composes 时保留全部能力名（供 workflow driver 解析原语），但只有 agent-facing 的进 agent 工具集。
- **P2 注册 4 个 building-block 能力**（`chat_runtime.py` 或新 `capabilities/` 模块）：
  各带工厂返回编排 callable（薄包装现有 `infra` 函数，不改函数本体）。
- **P3 grounded-write 改为真 workflow**：
  - workflow manifest：`composes=["research-loop"/"recursive-fanout","writing-microloop","number-check"]`，
    `execution_mode=GUARDED`，`factory=make_grounded_write_tools`（产 driver 工具）。
  - 原 `grounded-writing` capability 名 → 作为 workflow 的别名保留（CLI `--capabilities grounded-writing`
    与 SKILL.md 不破），或迁为 workflow 名。driver 工具集不变。
  - `run_brief` 内部：把 `write_section` / `number_check` 的直接调用改为**经 building-block 能力的解析入口**
    （一个 `BuildingBlocks` 门面，从注册表取原语），使组合显式、可替换。
- **P4 薄 sysprompt 审计**：确认 policy 全在 `prompts/*.md`；runtime sysprompt 领域无关（已是）。
- **P5 测试全绿**：跑 pytest；补角色区分 + workflow 组合的单测。

### 向后兼容

- CLI `write --capabilities grounded-writing` 继续可用（别名解析到 workflow）。
- SKILL.md / plugin `targets` / `.session.json` 里出现的名字保持可解析。
- `run_brief` 对外签名与产物（manuscript/evidence/judgment_queue/brief_state）不变。

---

## 4. 为什么这样切（第一性原理）

- **可复用性是编排层的属性，不是 agent 层的**：一个原语「可复用」意味着**多个骨架能组合它**，
  不意味着 agent 能直接调它。把二者混为一谈，就会为了「复用」而把实现细节升成 agent 工具，违背不变量 9。
- **组合点显式化 = 换实现不改骨架**：workflow 从 `composes`+注册表解析原语，未来把研究子环换成别的检索策略、
  把写作微环换成 plan-first 变体，只动 manifest/注册，不动骨架编排。
- **为 B1（数据计算骨架）铺路**：数据计算骨架将复用 `research-loop`（了解数据）与 `writing-microloop`（组织输出），
  只换掉中间的「计算」原语。本次拆解让那次复用是「组合已注册能力」，而非再抄一遍。
