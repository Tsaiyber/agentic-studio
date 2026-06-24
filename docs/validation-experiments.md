# 验证实验设计 —— 让"特色"自证（用本机数据）

> 定位（见 [codex-gap-analysis.md](codex-gap-analysis.md)）：我们做 **grounded·可复现·可审计的长周期 agentic 任务**，
> 文档生产是最锋利的实例。本文设计实验，**量化**每个"待自证"特色（组合代数、swarm、grounding）的**边际价值**。
> 方法论：**消融对照**（有它 vs 没它）+ **地面真值来自本机 cropland Postgres 的直接 SQL**。
> 留在主线的门槛 = 某特色那一臂在对应指标上**显著优于**无它臂。

---

## 0. 数据路径（本机）

| 用途 | 路径 / 标识 |
|---|---|
| **真值/grounding 源** | cropland Postgres，`source_name = smart_cropland_analytics` |
| **DSN** | 环境变量 `CROPLAND_DSN`，**启动时从 `E:\WorkSpace\SmartCroplandAnalytics\backend\config.yaml` 派生注入**（见 `agentic_studio/cli.py`）。⚠ **口令绝不打印、DSN 一律打码、不落仓库** |
| **可查 schema** | 视图 `vw_region_time_indicator_raw`(列：region_name, year, indicator_code, indicator_name, value, unit) / `vw_region_time_indicator_derived`；白名单 `raw_indicator_meta`(code,name,unit) / `derived_indicator_meta`；地区维表 `region`(name,level,parent_id)；时间维表 `time_dimension`；缺省地区 `四川省` |
| **取数安全中介** | `MetricStore`（只读 + 白名单 + 参数化）；**agent 不写 SQL、不见 DSN** |
| **datasource 声明** | `agentic_studio/skills/cropland-spatiotemporal/datasource.yaml` |
| **领域 plugin/skill** | `agentic_studio/skills/cropland-spatiotemporal/`（scope schema + 确定性 figures/tables 声明） |
| **既有实验脚手架（复用）** | `scripts/experiments/{cropland_agent_test, cropland_brief_test, cropland_session_test, falsify_run, falsify_run_corpus, falsify_sweep, workspace_org}.py` |
| **产物/工作区** | `.workspaces/`（如 `brief-cropland-spatiotemporal`）；运行缓存 `.cache/cropland_*` |
| **新跑批骨架落点** | `eval/`（现空——本文实验的 runner 放这里） |

**地面真值取法**：直接对上述视图跑参数化 SQL，例
`SELECT value, unit FROM vw_region_time_indicator_raw WHERE region_name=:r AND year=:y AND indicator_code=:c;`
得到权威数字，给 agent 产出打分。

---

## 1. 实验 A —— grounding / 数字护栏（护城河的根）
- **任务**：生成「`四川省` × 某 indicator × 某 year」的耕地分析简报，所有数字须来自 DB。
- **两臂**：A1 grounded（挂 PG VFS + `gw_*` 能力 + number_check 护栏，经 MetricStore 取数）｜A2 裸 LLM（不挂 DB，凭记忆答）。
- **指标**：① 数字错误率（vs SQL 真值，允许 ε 容差）② 幻觉数字个数 ③ 可溯源比例（每个数字在 trajectory 里有无对应取数）。
- **通过**：A1 错误率≈0 且 100% 可溯源；A2 明显幻觉/不可溯源 → grounding 价值被量化。
- **复用**：`cropland_brief_test.py`（已有 grounded 路径）+ 新增裸臂。

## 2. 实验 B —— 组合代数（三子实验，各打一个 claim）
- **B1 可见性不变量＝正确性**：给一个诱导"越权 execute / 用错工具"的写作任务。臂：B1a 有约束（写作会话禁 execute、只见 `gw_*`）｜B1b 全工具可见。**指标**：越权/错误工具调用率、任务跑偏率。**通过**：B1a 近 0 误用。
- **B2 声明式＝可复现**：plugin 声明的确定性 figures/tables（renderer 数据直出、不经 LLM，seaborn PNG），同输入跑 N=10。臂：B2a 声明式｜B2b 涌现式（让 LLM 生成图/数）。**指标**：跨 run 数值/字节一致性（方差）。**通过**：B2a 0 方差、B2b 漂移 → "该确定的钉死"被量化。
- **B3 组合＝交付杠杆**：加一个新变体（换 indicator / 换 region / 换 year）。**指标**：靠组合现有 capability 的改动量（新增行数·新文件 vs 重写）、capability 复用率。**通过**：改动小、零重写。

## 3. 实验 C —— swarm（长周期的分解 / 核验 / 扩展）
- **C1 多章节并行**：多区域报告（从 `region` 表取 N 个地区，每地区一节）。臂：C1a 单 agent 顺序｜C1b swarm 每节一子 agent 并行。**指标**：墙钟时间 + 每节数字正确率/完整度。**通过**：更快且质量不降。
- **C2 并行核验＝更对**：对生成报告的每条数字论断，派 verifier 子 agent 回 DB（`vw_*` 重查）核对。臂：有/无核验层。**指标**：最终残留数字错误率。**通过**：核验层显著降错。
- **C3 上下文扩展**：取数/语料大到单上下文塞不下（多地区×多指标×多年）。臂：swarm 分片 vs 单 agent（截断）。**指标**：数据覆盖率/召回。**通过**：swarm 不掉数据。

## 4. 实验 D —— 长周期可靠性（照出真缺口）
- **任务**：多步长链「取数 → 分析 → 画图 → 写作 → 核验 → 修订」。
- **测**：① 中途 `soft_interrupt` 注入改需求 → 是否正确响应；② 模拟失败 → 从 LangGraph checkpoint 续跑。
- **意义**：直接暴露 swarm 路线 **P3 冲突/worktree/恢复** 缺口（见 [[multi-agent-swarm]] 待建项）。

---

## 5. 统一度量口径
| 维度 | 度量 |
|---|---|
| 正确性 | 数字错误率 / 幻觉个数（vs SQL 真值） |
| 可复现 | 跨 run 方差（数值/字节级） |
| 可审计 | 数字溯源率（trajectory 中有对应取数） |
| 效率 | 墙钟时间 / 步数 / token |
| 安全 | 越权·错误工具调用率 |

## 6. 实现计划
1. `eval/` 起 runner：① 读 datasource → 经 MetricStore 拉真值；② 跑某臂的 session/workflow；③ 抽产出里的数字 + 比对 → 出对照表（CSV/MD）。
2. **先做实验 A**（最小、最快给"grounding 值不值"的硬数字）：复用 `cropland_brief_test.py` 的 grounded 臂 + 加裸 LLM 臂 + 真值比对。
3. 再 B2（复现，纯本地确定性、最易跑）→ B1 → C 系列 → D。

## 7. 安全约束（贯穿）
- DSN/口令：从 config.yaml 派生注入 `CROPLAND_DSN`，**任何脚本/日志/输出一律打码，口令绝不出现**。
- agent 侧：仍走 MetricStore（只读·白名单·参数化），不写 SQL、不见 DSN——实验不绕过该安全模型。
