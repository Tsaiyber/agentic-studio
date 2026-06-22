# 多 agent 组织：确定性 fanout 与动态 swarm 并存

本文定义 agentic-studio 的多 agent 组织。核心立场：动态多 agent 应当引入，但不取代现有的确定性 fanout——两条路径均需保留，且各自的适用场景与边界需明确划分。设计借鉴 jcode（[[reference-jcode-architecture]]，位于 `../jcode`），并映射到本项目的 deepagents / Mirage / Python 栈，服从既有 harness（[platform.md](platform.md) §7 的 `execution_mode` 三档与四道权限围栏）。

最近更新：2026-06-22。状态：机制已实现并测试，部分接线为 target（§5）。

---

## 1. 三种机制及其分工

| 机制 | 形态 | 适用 | execution_mode |
|---|---|---|---|
| A. 子 agent 委派（deepagents 原生 SubAgent） | 进程内嵌套调用，子返回父 | 单个回合内的有界子任务 | autonomous |
| B. 确定性 map-reduce fanout（`infra/research/fanout.py`） | planner 控树，以代码 spawn 叶子，barrier 加确定性 merge | 有界、可复现、可审计的并行分解（研究 grounding，engineering §3.2） | scripted / guarded |
| C. 动态 swarm | 独立对等 session、递归 spawn 树、相互通信、共享演进计划 | 开放式、长时、需协商的协作（结构在过程中涌现） | autonomous |

三者为嵌套关系，而非并列替代：

- C（swarm）是外层动态层；B（确定性 fanout）是 swarm agent 可调用的有界工具；A 是单 agent 的快捷委派。
- 研究 grounding 这类要求可复现、成本有界的部分始终走 B（此为设计上的刻意选择，以保证可复现与可审计；engineering §3.2）；swarm 仅在需要协商与涌现时使用。
- 概括而言：B 是可复现的内核，C 是动态的外壳，C 内部可调用 B。C 不取代 B。

两条路径均需保留的原因：B 提供确定性、可复现性与有界性（grounding 的基础）；C 提供开放式协作（B 的刚性无法承载的任务）。仅有 B，复杂的涌现型任务无法推进；仅有 C，研究 grounding 失去可复现性与成本上界。

---

## 2. swarm 子系统

### 2.1 软中断注入

消息进入每个 agent 的 inbox 队列，在 agent 循环的安全点注入为 user message。借鉴 jcode 的 `SOFT_INTERRUPT.md`：

- 硬约束：`tool_use` 必须紧跟 `tool_result`，二者之间不可插入消息。
- 安全点 D（所有工具完成、下次模型调用之前，默认且最稳妥）、B（无工具的回合结束）、C（工具之间，仅用于 urgent，需先为被跳过的工具补 stub result）。
- deepagents 落地：一个 `AgentMiddleware.before_model` 钩子（即注入点 D）——每次模型调用前排空本 session 的 inbox，将 DM、计划更新、lifecycle 通知、用户注入追加进 messages。
- 同一机制服务三类用途：agent 间通信投递、判断队列的 GATE② 注入、以及工具人审闸（替代“阻塞工作线程”的早期实现）。

### 2.2 agent 运行期注册表（由 server 持有）

引擎中维护一张活动 agent 表：`session_id` 映射到 `{parent/coordinator id, depth, swarm_id, lifecycle, inbox}`。

- 祖先与深度由 `report_back_to`（父边）链反推；每个 agent 拥有自身 spawn 的子树。
- 经 swarm 快照持久化，可在 reload 后存活（§2.6）。
- 现有 `infra/session_registry.py`（文件态）之上，增设一个运行期 registry（内存加快照）。

### 2.3 spawn 原语（工具）

`spawn_agent(scope, model?, mode?)` 经 `build_chat_session` 建立子 session，登记父边、swarm_id 与 depth。

- 深度与预算封顶（对应 jcode 的 MAX_DEPTH=5 与本项目的第 4 道围栏）：runaway spawn 是首要风险，须硬封顶。
- 仅在 autonomous 档可用；guarded / scripted 仅可走 B（受控 fanout，禁止裸 spawn，platform §7.2）。
- 子 session 复用现有的 Mirage workspace 与 SqliteSaver（每 session 隔离 VFS 与线程态）。

### 2.4 通信

DM、broadcast、channel、共享 context key 全部经 §2.1 的软中断投递（运行中的 agent 在安全点接收）。

- 已完成或空闲的 agent 不因消息自动续跑（沿用 jcode 策略），仅在 coordinator 派发任务、唤醒或 respawn 时运行。
- 三种读取方式：status 快照（无锁，busy 时亦可读）、summary feed（工具意图加简要结果）、full context（开销大，谨慎使用）。

### 2.5 共享计划、coordinator 与完成报告

- 每个 swarm 对应一个 VersionedPlan（server 级，按 swarm_id）；propose / approve / assign 仅 coordinator（root session）可执行（单写者，防止计划不一致）。
- 嵌套子树经 spawn prompt、DM、stop 自治，不触及共享计划。
- 完成报告策略：被 spawn 或 assign 的 agent 每个工作回合以一条有效的 final response 收尾，server 自动以软中断形式转发给 parent 或 coordinator（非 `done` 信号，非工具流水）。

### 2.6 冲突、隔离与恢复

- 乐观无锁：以 Mirage workspace 的 file-touch 通知做冲突检测，相关 agent 经 DM 协商。
- 可选的 git worktree-per-scope：仅大改动或高风险时启用；worktree manager 负责集成，其余情况共享主 workspace。
- 恢复：swarm registry 与计划快照（扩展 `.session.json` 与各 session 的 `.thread.sqlite`），在 reload 或崩溃后重建（借鉴 jcode 的 daemon snapshot 与 session journal）。

---

## 3. 配套机制

- **provider 模型目录**（`infra/providers/catalog.py`）：声明式映射 `provider:model` 到 `{上下文窗口, 成本, 能力, auth env}`，使 swarm 可按档路由（叶子用低成本模型，coordinator 用 frontier），替代散落于 `llm.py` 的模型常量。借鉴 jcode 的 provider-metadata。
- **session journal 与恢复**：见 §2.6。

---

## 4. 与既有 harness 的关系

- **execution_mode**：autonomous 可使用 swarm（spawn 与通信）；guarded / scripted 仅受控 fanout（B），禁止裸 spawn。
- **四道权限围栏**（platform §7.2）框定 swarm：挂载集、policy 门、sandbox、预算与深度上限（spawn 树的封顶即第 4 道）。
- **UnitRegistry**：swarm 能力作为一个 capability 单元（spawn / dm / plan 工具集加 SKILL.md policy）。
- **判断队列**：复用 §2.1 的软中断注入；GATE② 与 agent 间通信共用同一投递通道。

---

## 5. 实现阶段与状态（2026-06-22，分支 feat/desktop-app）

| 阶段 | 内容 | 实现位置 | 状态 |
|---|---|---|---|
| P0 软中断注入 | `before_model` 中间件加每 session inbox（安全点 D） | `infra/soft_interrupt.py` | 已实现，3 单测加 live |
| P1 注册表、spawn、通信 | AgentRegistry（深度封顶）、DM / broadcast、SwarmRuntime 的 spawn-and-run 与完成报告回父 | `infra/swarm/{registry,runtime}.py` | 已实现，单测加 live |
| P2 计划与 coordinator | VersionedPlan（coordinator 单写），接入 runtime（spawn 记 running，报告后转 done），plan_status 工具 | `infra/swarm/plan.py` | 已实现，5 单测加 live |
| P3 冲突、恢复、worktree | FileTouchTracker（无锁冲突，DM 通知双方）、snapshot / restore、WorktreeManager（worktree-per-scope 的 create / commit / integrate） | `infra/swarm/{conflict,worktree}.py` 加 runtime | 已实现，5 单测 |
| P4 provider 目录 | model 到 tier 的路由（coordinator 用 frontier，leaf 用 cheap），按 key 过滤 | `infra/providers/catalog.py` | 已实现，3 单测 |
| CLI 接线 | `agentic-studio swarm <task>`（coordinator 运行，可 spawn，等待完成，汇总并打印计划） | `cli.py` | 已实现，端到端 live |

全程未改动 B（确定性 fanout）；swarm 将其作为有界工具嵌套调用。合计约 80 单测加 4 项 live 实测，全部通过。

待接线项（非算法层）：将 swarm 接入 server 的 REST / WS（`server/app.py`），使桌面应用可启动 swarm（CLI 已打通）；autonomous 普通会话默认注入 swarm 工具（`build_chat_session` 已支持 `extra_tools`，仅缺开关）。

---

## 6. 风险与纪律

1. **C 不取代 B。** 研究 grounding 的可复现性与有界性依赖 B；swarm 仅用于协商与涌现场景，且其内部仍调用 B 完成 grounding。
2. **深度与预算硬封顶。** runaway spawn 是首要事故源（第 4 道围栏，非可选项）。
3. **软中断遵守 tool_use 与 tool_result 的配对。** 非 urgent 注入一律在 D 点进行，不插入工具结果之间。
4. **乐观无锁须配合冲突检测。** 缺少 file-touch 检测与 DM 协商时，并行写入会相互覆盖。
5. **计划单写。** VersionedPlan 仅 coordinator 可修改；多写者会导致共享计划不一致。
