# agentic-studio 文档

agentic-studio 是一个基于工作区（workspace-based）的 agent runtime / harness：一个**领域无关**的对话平台，承载可插拔的功能单位（capability / workflow / plugin）。技术栈为 deepagents（基于 LangGraph）、Mirage（虚拟文件系统）与 Docling（文档对象模型），支持 DeepSeek、Anthropic 等模型。

项目的核心设计指标为**可操作复杂度上限**，定义为 `f(有限带宽, 抽象, AI 工具)`：三个变量中只有「抽象」可设计，故通过正确的抽象，使有限的人类判断能够操控尽可能大的任务复杂度。衡量标准落在「同一用户能把多复杂的任务完成至可交付状态」，benchmark 准确率不在其列。

已落地两个 workflow 骨架：**有据写作**（grounded-write，检索密集）与**数据计算**（data-compute，计算密集），加一个领域 plugin。骨架可复数是结构事实——平台不绑定任何具体领域，文档生产属于首个落地实例。

## 文档导航

| 文档 | 内容 | 适用读者 |
|---|---|---|
| [architecture.md](architecture.md) | 设计依据：北极星指标、控制论地基、架构不变量 | 需理解设计根据者、外部评审 |
| [platform.md](platform.md) | 平台如何承载功能：系统骨架（两根正交主轴）、统一契约与注册表、执行模式、权限围栏、横切服务 | 新增能力或 plugin 者 |
| [engineering.md](engineering.md) | 实现现状（as-built）：代码分层、模块清单、子系统、CLI、测试、依赖 | 修改代码者 |
| [multi-agent.md](multi-agent.md) | 多 agent 组织：确定性 fanout 与动态 swarm 并存 | 实现并行或协作任务者 |
| [roadmap.md](roadmap.md) | 待建项与优先级：承载契约、workflow 骨架、生态接轨、学习与评测基础设施 | 规划与排期者 |
| [refactor-capability-decomposition.md](refactor-capability-decomposition.md) | grounded-write 拆解为 workflow + 可复用 building-block 能力（capability 两种角色的精确化） | 修改承载/组合结构者 |
| [data-compute-skeleton.md](data-compute-skeleton.md) | 第二个 workflow 骨架（数据计算）+ 受控计算 sandbox + 计算 grounding（B1/B2 设计与 P0 落地） | 建计算类能力者 |
| [legacy/](legacy/README.md) | 历史归档（2026-06-22 重写前的旧文档） | 查阅设计沿革 |

建议阅读顺序：首次阅读按 architecture → platform → engineering；仅需修改某一子系统时，直接查阅 engineering 对应章节。

## 现状概览（2026-06-22）

- **平台**：三层模型 runtime / 功能单位 / plugin；单一 `UnitRegistry` 承载 capability、workflow、plugin 三类（`core/unit.py`）。capability 分两角色：agent-facing（注入工具）与 building-block（编排原语，供 workflow 组合，见 [refactor-capability-decomposition.md](refactor-capability-decomposition.md)）。
- **能力/工作流**：`grounded-writing` 为 workflow，组合 4 个可复用 building-block 原语（研究子环 / 递归fanout / 写作微环 / number_check）；叶子能力 `metric-query`、`plotting`、`python-exec`、`geoio`；首个 plugin 为 `cropland-spatiotemporal`（耕地时空简报，已完成端到端验证）。
- **harness runtime 前沿（context engineering + 自扩展）**：`ToolResultOffload` 中间件（大工具结果入历史前卸载到 `tool_outputs/`，只留预览+read_file 指针）；`memory`（分层记忆：工作层 remember/recall + 长期 search_memory）；`skills`（自扩展：运行期 create_skill 自造 / load_skill 加载 / unload_skill 卸载会话 skill，`workspace/skills` 被 list/launch 发现，无需重建引擎）；`compaction`（compact 把进展压成 `/progress.md` 可续跑检查点）。全部 provider 无关、确定性、workspace-as-state。
- **多 agent**：确定性 fanout（`infra/research`）与动态 swarm（`infra/swarm`：软中断、spawn、单写计划、worktree 隔离）并存。
- **入口**：CLI（`info`/`chat`/`research`/`repl`/`write`/`brief`/`swarm`/`sessions`）。项目为纯 Python 库 + CLI，不含 HTTP 服务与 GUI 层。
- **未验证的核心假设**：draft-first、判断队列与人在环采样控制能否真正提升可操作复杂度上限。此为项目的核心主张，也是唯一缺乏外部背书、需通过可证伪实验校准的部分（见 [architecture.md](architecture.md) §6）。
