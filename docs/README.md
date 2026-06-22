# agentic-studio 文档

**agentic-studio** 是一个 **workspace-based 的 agent runtime / harness**：一个领域无关的对话平台，承载可插拔的「功能」（能力 / workflow / plugin），其上落地的首个产品能力是**有据写作（grounded-write）**。技术栈 deepagents（on LangGraph）+ Mirage（VFS）+ Docling（文档模型），跑 DeepSeek / Anthropic 等模型。

北极星不是 benchmark 准确率，而是**可操作复杂度上限** = `f(有限带宽, 抽象, AI 工具)`——用正确的抽象，让稀缺的人类判断撬动尽可能大的复杂度。

## 文档导航（一条主线，按需深入）

| 文档 | 回答什么 | 读者 |
|---|---|---|
| [`architecture.md`](architecture.md) | **为什么** —— 北极星、控制论地基、架构不变量 | 想理解设计根据的人；外部评审 |
| [`platform.md`](platform.md) | **平台怎么承载功能** —— 三层、统一契约/注册表、执行模式、权限围栏、横切服务 | 加新能力 / plugin 的人 |
| [`engineering.md`](engineering.md) | **实现现状（as-built）** —— 代码分层、模块、子系统、CLI、测试、依赖 | 改代码的人 |
| [`multi-agent.md`](multi-agent.md) | **多 agent** —— 确定性 fanout + 动态 swarm（两路并存） | 做并行/协作任务的人 |
| [`packaging.md`](packaging.md) | **桌面分发** —— Tauri 壳 + Python 引擎 sidecar 打包 | 出 exe 的人 |
| [`legacy/`](legacy/README.md) | 历史归档（2026-06-22 重写前） | 查论证血脉 |

**阅读顺序**：第一次读 `architecture` → `platform` → `engineering`；只想改某子系统直接看 `engineering` 对应节。

## 现状速览（2026-06-22）

- **平台**：三层 runtime / 能力 / plugin；单一 `UnitRegistry` 承载 capability/workflow/plugin（`core/unit.py`）。
- **能力**：`grounded-writing`、`metric-query`；首个 plugin `cropland-spatiotemporal`（耕地时空简报，端到端验证过）。
- **多 agent**：确定性 fanout（`infra/research`，grounding 命脉）+ 动态 swarm（`infra/swarm`，软中断/spawn/单写 plan/worktree 隔离）。
- **入口**：CLI（`info/chat/research/repl/serve/write/brief/swarm/sessions`）+ 引擎 API（FastAPI REST+WS）+ 桌面壳（Tauri，开发中）。
- **核心赌注（未验）**：draft-first + 判断队列 + 人在环采样 能否真抬高复杂度上限——这是项目的灵魂，也是唯一无外部背书、需可证伪实验校准的部分（见 `architecture.md` §核心赌注）。
