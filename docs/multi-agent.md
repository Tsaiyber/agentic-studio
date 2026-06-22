# 多 agent 架构：确定性 fanout + 动态 swarm（两路并存）

本文定义 agentic-studio 的多 agent 组织。核心立场（用户定调）：**动态多 agent 要上，但不取代
现有确定性 fanout —— 两条路都需要，且要分清各自的场景与边界。** 借鉴 jcode（[[reference-jcode-architecture]]，
`../jcode`），但映射到我们的 deepagents/Mirage/Python 栈，并服从既有 harness（[`platform.md`](platform.md) §7 的
`execution_mode` 三档 + 四道权限围栏）。

最近更新：2026-06-22 · 状态：设计稿（待评审后分阶段建）

---

## 1. 三种机制，分场景用（不互相取代）

| 机制 | 形态 | 适用 | execution_mode |
|---|---|---|---|
| **A. 子 agent 委派**（deepagents 原生 SubAgent） | 进程内嵌套调用，子返回父 | 一个回合内的有界子任务（"帮我查一下 X 再继续"） | autonomous |
| **B. 确定性 map-reduce fanout**（`infra/research/fanout.py`，已有） | planner 控树、**代码** spawn 叶子、barrier + 确定性 merge | **有界、可复现、可审计**的并行分解（研究 grounding，engineering §3.2） | scripted/guarded |
| **C. 动态 swarm**（新） | 独立**对等 session**、递归 spawn 树、互相通信、共享演进 plan | **开放式、长跑、需协商**的协作（结构在过程中涌现） | autonomous |

**关键：三者嵌套，不并列替代。**
- C（swarm）是**外层动态层**；B（确定性 fanout）是 swarm agent 可调用的**有界工具**；A 是单 agent 的快捷委派。
- 研究 grounding 这种「要可复现、要 bounded 成本」的部分**始终走 B**（设计上刻意选的，保住可复现/可审计；engineering §3.2）；swarm 只在「要协商、要涌现」时上。
- 一句话：**B 是可复现的内核，C 是动态的外壳，C 里可以调 B。** 绝不用 C 把 B 冲掉。

**为什么两条都要**：B 给确定性/可复现/有界（grounding 命脉）；C 给开放式协作（B 的刚性装不下的任务）。
只有 B → 复杂涌现任务卡死；只有 C → 研究 grounding 失去可复现与成本上界。

---

## 2. swarm 子系统（借 jcode，映射到我们的栈）

### 2.1 软中断注入（**最先建，杠杆最高**）
消息进**每 agent 的 inbox 队列**，在 agent loop 安全点注入为 user message。借 jcode `SOFT_INTERRUPT.md`：
- 硬约束：`tool_use` 必须紧跟 `tool_result`，中间不插消息。
- 安全点 **D**（所有工具完、下次模型调用前，默认最稳）/ **B**（无工具回合结束）/ **C**（工具间，仅 urgent，先给跳过工具补 stub result）。
- **deepagents 落地**：一个 `AgentMiddleware.before_model` 钩子（= 注入点 D）——每次模型调用前 drain 本 session inbox，把 DM/plan 更新/lifecycle/用户注入 追加进 messages。
- **一石三鸟**：这套同时是 ① agent 间通信投递、② 判断队列 GATE② 的注入、③ 权限闸的优雅替代（替掉现在「阻塞工作线程」那版 P3）。

### 2.2 agent 运行期注册表（server 持有）
引擎里一张活 agent 表：`session_id → {parent/coordinator id, depth, swarm_id, lifecycle, inbox}`。
- 祖先/深度由 `report_back_to`（父边）链反推；每个 agent 拥有自己 spawn 的子树。
- **survives reload**：随 swarm 快照持久（§2.6）。
- 现有 `infra/session_registry.py`（文件态）升级出一个**运行期** registry（内存 + 快照）。

### 2.3 spawn 原语（工具）
`spawn_agent(scope, model?, mode?)` → `build_chat_session` 建子 session，登记父边 + swarm_id + depth。
- **深度/预算封顶**（= jcode MAX_DEPTH=5，对应我们的第 4 道围栏）：runaway spawn 是头号风险，硬封顶。
- 只在 `autonomous` 档可用；`guarded/scripted` 仍只能走 B（受控 fanout、禁裸 spawn，platform §7.2）。
- 子 session 复用我们已有的 Mirage workspace + SqliteSaver（每 session 隔离 VFS + 线程态）。

### 2.4 通信
DM / broadcast / channel / 共享 context key，全部经 §2.1 软中断投递（运行中 agent 在安全点收）。
- 完成/空闲的 agent **不因消息自动续跑**（jcode 策略）——只在 coordinator 派活/唤醒/respawn 时跑。
- 三种读：status 快照（无锁、busy 也可读）/ summary feed（工具意图+简果）/ full context（重、慎用）。

### 2.5 共享 plan + coordinator + 完成报告
- 每 swarm 一个 **VersionedPlan**（server 级，按 swarm_id）；propose/approve/assign **只 coordinator（root session）** 能做（单写者，防 plan 不一致）。
- 嵌套子树靠 spawn prompt/DM/stop 自治，不碰共享 plan。
- **完成报告策略**：被 spawn/assign 的 agent 每个工作回合以一条有用 final response 收尾，server 自动作软中断转发给 parent/coordinator（不是 `done`、不是工具流水）。

### 2.6 冲突 + 隔离 + 恢复
- **乐观无锁**：Mirage workspace 的 file-touch 通知做冲突检测 → 相关 agent 直接 DM 协商。
- **可选 git worktree per scope**（我们有 git）：大改/高风险才用；worktree manager 负责集成；其余共享主 workspace。
- **恢复**：swarm registry + plan 快照（扩 `.session.json` + 各 session 的 `.thread.sqlite`），reload/崩溃后重建（借 jcode daemon snapshot + session journal 思想）。

---

## 3. 配套借鉴
- **provider 模型目录**（`infra/providers/catalog.py`，新）：声明式 `provider:model → {ctx 窗口, 成本, 能力, auth env}`。让 swarm **按档路由**（叶子用便宜模型、coordinator 用 frontier）。替掉现在 `llm.py` 里散的模型常量。借 jcode `provider-metadata`。
- **session journal/恢复**：见 §2.6。

---

## 4. 服从既有 harness（不另起炉灶）
- **execution_mode**：`autonomous`=可 swarm（spawn+通信）；`guarded/scripted`=只受控 fanout（B），禁裸 spawn。
- **四道权限围栏**（platform §7.2）照旧框住 swarm：① 挂载集 ② policy 门 ③ sandbox ④ **预算/深度上限**（spawn 树的封顶就是第 4 道）。
- **UnitRegistry**：swarm 能力作一个 capability 单元（spawn/dm/plan 工具集 + SKILL.md policy）。
- **判断队列**：复用 §2.1 软中断注入；GATE② 与 agent 间通信走同一投递管。

---

## 5. 分阶段建 —— **已全部建成 + 测过**（2026-06-22，分支 feat/desktop-app）
| 阶段 | 内容 | 落点 | 状态 |
|---|---|---|---|
| **P0 软中断注入** | `before_model` 中间件 + 每 session inbox（安全点 D） | `infra/soft_interrupt.py` | ✅ 3 单测 + live |
| **P1 注册表 + spawn + 通信** | AgentRegistry（深度封顶）+ DM/broadcast + SwarmRuntime spawn-and-run（工具在 runtime 内）+ 完成报告回父 | `infra/swarm/{registry,runtime}.py` | ✅ 单测 + live |
| **P2 plan + coordinator** | VersionedPlan（coordinator 单写）+ 接进 runtime（spawn 记 running→报告后 done）+ plan_status 工具 | `infra/swarm/plan.py` | ✅ 5 单测 + live |
| **P3 冲突 + 恢复 + worktree** | FileTouchTracker（无锁冲突→DM 双方）+ snapshot/restore + WorktreeManager（worktree-per-scope create/commit/integrate） | `infra/swarm/{conflict,worktree}.py` + runtime | ✅ 5 单测 |
| **P4 provider 目录** | model→tier 路由（coordinator=frontier / leaf=cheap）+按 key 过滤 | `infra/providers/catalog.py` | ✅ 3 单测 |
| **CLI 接线** | `agentic-studio swarm <task>`（coordinator 跑→可 spawn→等完成→汇总→打印 plan） | `cli.py` | ✅ live 端到端 |

全程 **B（确定性 fanout）不动**；swarm 把它当有界工具嵌套调用。共 **80 单测 + 4 live 实测**全绿。

**剩余接线（非算法）**：把 swarm 接进 **server REST/WS**（`server/app.py`）让桌面 app 能起 swarm（CLI 已通）；
autonomous 普通会话默认注入 swarm 工具（`build_chat_session` 已支持 `extra_tools`，差个开关）。

---

## 6. 风险与纪律（"要小心"）
1. **别让 C 取代 B**：研究 grounding 的可复现/有界靠 B；swarm 只在协商/涌现场景上，且内部仍调 B 做 grounding。
2. **深度/预算硬封顶**：runaway spawn 是头号事故源（第 4 围栏，非可选）。
3. **软中断守 tool_use/tool_result 配对**：非 urgent 一律 D 点注入，别插进工具结果之间。
4. **乐观无锁要配冲突检测**：没有 file-touch 检测 + DM 协商，并行写会互相覆盖。
5. **单写 plan**：VersionedPlan 只 coordinator 改，多写者会让共享 plan 不一致。
