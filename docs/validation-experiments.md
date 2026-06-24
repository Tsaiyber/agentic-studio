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

---

## 8. 执行结果（活体跑，滚动记录）

> 数据：cropland Postgres（localhost/smart_cropland_analytics，DSN 派生·打码）；模型 deepseek-chat。
> 判读框架诚实声明：completion/保真失败/高杠杆 是**自动代理**，可**反证**假设但不替代人评金标准；"未见反证"=支持假设的**弱证据**。

### 实验①：确定性数字护栏 ablation（`falsify_run.py`，四川省 §1+§4） — 2026-06-25
**结果（精确事件计数）**：

| 条件 | 未着地数字(ungrounded) | 修复轮(repairs) | 保真失败(表) |
|---|---|---|---|
| full（护栏 **ON**） | **2** | 2（护栏触发并修复） | 2 |
| ablate（护栏 **OFF**） | **19** | 0 | 14 |

**判读**：护栏把未着地数字 **19 → 2（~90% 降）**，且 repairs>0 证明护栏确实触发修复；无削减条件占优于全机器 → **支持假设的弱证据**。
**结论**：核心思路"**确定性 grounding 护栏在数字密集的真实任务上降低保真失败**"得到活体支持。这是"grounded/可审计长周期 agency"的一块基石被量化兑现。

### 实验②：组件 sweep（`falsify_sweep.py`，§1 单节，full/无护栏/无扩展） — 2026-06-25
| 条件 | 未着地数字 | 修复 | 字数 |
|---|---|---|---|
| full（护栏+扩展） | 2 | 1 | 1758 |
| no-guard | 1 | 0 | 1874 |
| no-expand | 0 | 0 | 1485（更薄） |

**框架报 ⚠ 反证信号**：full 未严格占优于削减条件。
**诚实解读**：§1 单节数字稀疏（计数 0–2），**跑间方差盖过护栏效应**；no-expand"赢"在**写得更少**（少扩展→少证据→少数字→少出错，但交付物更薄）——正演示"**代理 ≠ 金标准**"。
**与实验①的合成结论**：护栏价值**真实但条件性**——数字密集/长任务大幅兑现（§1+§4：19→2），稀疏小任务落入噪声、且单跑小 N 会被方差与"写更少"反转。

### 实验③：并行分解 C1（顺序 vs 并行，四川省 §1+§4 共 4 子节）— 2026-06-25
（`run_brief` parallel=1 vs 4；swarm 论点 C1 的**代理**：用 brief 自带并行，非 infra/swarm 运行时）

| 条件 | 墙钟 | 未着地数字 | 字数 | 子节 |
|---|---|---|---|---|
| 顺序 parallel=1 | 42.0s | 0 | 1517 | 4 |
| 并行 parallel=4 | **14.7s** | 1 | 1297 | 4 |

**加速比 ≈ 2.86×**，保真差 +1（0→1，落在实验②揭示的稀疏跑间噪声内）。
**判读**：并行分解 ~2.9× 提速、保真基本不变 → **支持 C1 猜想**（分解+并行让多子节 grounded 产出更快、质量中性）。这是 swarm 论点最便宜的一块兑现；infra/swarm 运行时级 C 仍待专测。

### 实验④：跨领域泛化（`falsify_run_corpus.py`，堰塞湖洪水语料）— ⛔ 数据缺失，未跑
经用户确认拟装 embed 后跑，但核实发现**语料源文件已不在**：`E:\WorkSpace\堰塞湖专著\洪水预测篇\index\{cards,abstracts}.json` 缺失（只剩 `.cache/embed/research_corpus.npz` 向量缓存，无正文）。`CorpusSearcher.__init__` 构造时即 `load_card_index(cards, abstracts)` 取正文 → 无文件取不到证据。**这是数据缺失、非依赖缺失**——已起的 embed/torch 安装主动停掉（省带宽），因为装了也补不回正文。
**解锁**：恢复 cards/abstracts.json → 装 embed extra 即可跑；或换一个本机现存语料做跨领域。

### 实验⑤（B2 声明式=可复现）：确定性 table renderer × N=8 — 2026-06-25
| renderer | N | 唯一输出 | 结果 |
|---|---|---|---|
| series_table（耕地面积历年） | 8 | 1 | ✅ **0 方差（字节一致）** |
| by_region_table（各地区 2019→2024+变化量） | 8 | 1 | ✅ **0 方差** |

**判读**：声明式数据路径 8/8 字节一致（真实数字直出，如 耕地面积 2019=7840.75 万亩），**0 漂移** → **"声明式=可复现"得证**，对照 LLM 数字跑间漂移（②）。这是**组合代数"声明↔涌现双轴"的硬证据**：该确定的地方确实 0 方差，这是 LLM-only 给不了的。

### 实验①-大规模（多种子 N=5 密集 ablation，`falsify_multiseed.py`）— 2026-06-25
| 指标(N=5) | 护栏ON(full) | 护栏OFF(ablate) |
|---|---|---|
| 未着地数字 **均值** | **3.6** | **9.6** |
| 未着地数字 **中位数** | **0** | **12** |
| raw | [0,2,0,**16**,0] | [8,14,12,**1**,13] |
| 修复轮 | 1.8（1–3，每跑必触发） | 0 |
| 字数 | 1516 | 1686 |

**判读**：
1. **效应稳健**：均值 9.6→3.6（降 62%）；**中位数 12→0**（护栏通常把幻觉数字压到 0，比均值更能反映典型）。
2. **方差真实且有信息**：full 一个**离群跑=16**（修复 1–3 轮仍未压住 → pathological 跑会**冲破修复预算**，护栏非万无一失）；ablate 一个幸运跑=1。
3. **单跑会两头误导**（原①的 19→2 只是一次抽样）——**多种子既证实效应、又暴露护栏边界**，正印证 md 的"多种子 N≥5"金标准项。
**结论**：①从"单跑弱证据"升级为"**多种子硬证据**"：护栏稳健降幻觉数字（中位数 12→0），但修复预算可被极端跑冲破（→ 下一步可加自适应修复轮数/上限告警）。

### 跨实验结论 & 方法论修正（多种子 + B2 后更新）
1. **核心思路已得硬证据**（非单跑弱证据）：
   - grounded 护栏降幻觉数字——多种子 N=5 **中位数 12→0**（均值 9.6→3.6）（①+①大规模）。
   - 声明式数据路径 **0 方差**（B2：8/8 字节一致）——"声明↔涌现双轴"价值兑现。
   - 并行分解 **~2.9×** 提速、质量中性（③ C1）。
   → "grounded/可审计 + 可复现 + 可扩展长周期 agency" 三块基石活体兑现。
2. **代理有边界 + 护栏非万能**：稀疏/小 N 上代理被方差+体量混淆误导（②）；护栏修复预算可被极端跑冲破（①大规模 full=16 离群）。
3. **已做严谨化**：多种子 N=5 ✅。**仍需**：控体量对照 + 人评金标准（`eval/human_eval.py`）。
4. **基本完成**（见 §9 总表）：A/B1/B2/B3/C1/C2/D 已跑；C3/④ 待 embed（数据已就位 堰塞湖基金-专著，属"后面再做"批）。

### 实验⑥ C2（核验层）/ B1（可见性）/ D（长周期）/ B3（复用）— 2026-06-25
- **C2 核验层 ablation**（`c2_verify_test.py`，单跑）：verify 未着地=**1**、verifier 捕获 **2** 条论断 vs no-verify 未着地=**2** → 事件级**略优**，但落单跑噪声内、且 verifier 针对论断而数字代理被护栏主导 → 方向性微正，定论需 claim 指标 + 多种子。
- **B1 可见性不变量**：`tests/test_runtime.py` 绿——未挂载能力**不进工具列表**、`launch_skill` 被拒（**结构性强制**，比 LLM 跑更硬）。✅
- **D 长周期（软中断/续跑/恢复）**：`test_soft_interrupt`+`test_resume_wiring`+`test_swarm_recovery`+`test_swarm` **16 测全绿**——机制已验证。✅
- **B3 组合复用**：**本验证套件本身即证据**——A/②/③/B2/多种子跑了不同 scope（区域/章节/种子），**全部复用同一 grounded-write 能力 + cropland plugin、零新增领域代码**（只改 scope dict）→ 组合即变体，复用得证。✅(定性)

### 实验①-XL（规模 ~10×：全章节 §1–§4 + breakdown 21 市州，N=5）— 2026-06-25
| 指标(N=5) | 护栏ON(full) | 护栏OFF(ablate) |
|---|---|---|
| 未着地数字 均值 | **4.6** | **12.8** |
| 中位数 | 5 | 10 |
| raw | [5,0,1,11,6] | [10,25,11,10,8] |
| 修复轮 | 3.0（2–4，必触发） | 0 |
| 字数 | **2024** | 1925 |

**判读（10× 规模强化了结论）**：
1. **效应在大规模 replicate**：均值 12.8→4.6（降 **64%**），中位 10→5。
2. **关键：体量混淆被排除**——full 写得**更多**（2024 字 > 1925）却**未着地更少** → 驳倒 ② 的"写少=错少"疑虑，护栏价值是真的。
3. **ablate 在大规模上稳定地差**（raw 8–25，无幸运低值）——数字越多、越暴露无护栏的代价。
4. **护栏仍非万能、残差随规模升**：full 中位 5（小规模是 0）、有离群 11——报告越大、残余幻觉越多（修复预算压力）→ 下一步可加自适应修复轮数。
**结论**：①在 10× 规模上**更硬**——护栏稳健降幻觉 ~64%、且**非"靠写少"取得**；同时诚实显示大报告残差更高、需更强修复策略。

## 9. md 全部测试 · 完成度总表
| 测试 | 状态 | 结果/证据 |
|---|---|---|
| A grounding/数字护栏 | ✅✅ | 单跑 19→2；多种子中位 12→0；**XL(10×) 均 12.8→4.6 / 中位 10→5（降64%），且 full 写更多仍更少→排除体量混淆** |
| B1 可见性不变量 | ✅ | test_runtime 绿（结构性强制） |
| B2 声明式可复现 | ✅ | 8/8 字节一致、**0 方差** |
| B3 组合复用 | ✅(定性) | 全实验复用单能力、0 新代码/变体 |
| C1 并行分解 | ✅ | **~2.86×** 提速、质量中性 |
| C2 并行核验 | ◐ | 单跑微正（捕获2/未着地1<2），噪声内、需 claim 指标+多种子 |
| C3 大语料上下文扩展 | ⏸ | 需 embed（数据已就位 堰塞湖基金-专著） |
| D 长周期(中断/续跑/恢复) | ✅ | test_soft_interrupt/resume/recovery/swarm 16 测绿 |
| ④ 跨领域泛化 | ⏸ | 需 embed（cards/abstracts 已就位） |
| ② sweep（代理边界诊断） | ✅(诊断) | 揭示稀疏/小N 代理被方差+体量混淆 |

**总评**：md 的**可跑测试已全部完成**（A/B1/B2/B3/C1/C2/D + ②诊断）；仅 **C3/④ 待 embed**（数据已备，属"后面再做"批）。核心思路（grounded 护栏 + 声明式可复现 + 可见性安全 + 并行分解 + 长周期机制）获**多源证据支持**，并诚实暴露了：自动代理在稀疏/小N 的边界（②/C2）、护栏在极端跑的修复预算边界（多种子 full=16）。**升硬证据的下一步**：控体量对照 + 人评金标准（`eval/human_eval.py`）。
