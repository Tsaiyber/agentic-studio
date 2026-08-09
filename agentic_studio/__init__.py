"""agentic-studio —— 领域无关的 agent runtime / harness。

北极星是**可操作复杂度上限** `f(有限带宽, 抽象, AI 工具)`：三个变量里只有「抽象」可设计，
故全部工程努力都用于让同样多的人类判断操控更大的复杂度。人是低频采样的宏观控制器、agent 是
高频的微观控制器；平台承载功能、功能落地北极星，平台本身不是放大器（见 docs/architecture.md）。

分层纪律（architecture.md 不变量 6/8）：
- core/    纯数据契约（Pydantic），不导入任何 infra / 第三方 agent 库。
- infra/   适配层：deepagents / langgraph / mirage / docling 只在此出现，藏在 Protocol 之后。
- workflows/ 每个 workflow 私有的编排（骨架 × 领域）。
- skills/  SKILL.md（能力 policy 与领域 plugin）。
- session/ 组装 deep agent、运行会话（依赖 infra 的 Protocol）。
- cli.py   入口。
"""

__version__ = "0.1.0"
