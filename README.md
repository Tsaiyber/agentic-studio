# agentic-studio

**领域无关的 agent runtime / harness** —— 用正确的抽象，让有限的人类判断操控尽可能大的任务复杂度。

![Version](https://img.shields.io/badge/Version-0.6.0-green.svg)
![Python](https://img.shields.io/badge/Python-3.12+-blue.svg?logo=python&logoColor=white)
![uv](https://img.shields.io/badge/uv-0.10-DE5FE9.svg)
![License](https://img.shields.io/badge/License-Apache_2.0-green.svg)
![Made by](https://img.shields.io/badge/made_by-Tsaiyber-1f6feb.svg)

---

## 📖 核心理念

系统的出发点是一个上限问题：

```
可操作复杂度上限 = f(有限带宽, 抽象, AI 工具)
```

三个变量的地位不同——人的判断带宽有限且**不可扩**，AI 工具由外部演进决定，**只有「抽象」是可设计的**。因此全部工程努力都投在同一件事上：用正确的抽象，让同样多的人类判断操控更大的复杂度。衡量标准是一句话——一个专家能不能靠它把一件更难的事做完，且结果可信。

控制论地基由此确定：**人是低频采样的宏观控制器，agent 是高频的微观控制器**。用户只在离散检查点付出判断，省下的带宽用来抬高复杂度上限。这套地基是领域无关的——它描述「人与 AI 协作完成复杂任务」的控制结构，不绑定任何具体领域。

## 🎯 三条实践

**1 · 把复杂度转成判断队列**

runtime 的核心动作是把压倒性的复杂度压成一条**按杠杆排序、可逐条处置**的队列，交给用户。入队的是高杠杆枢纽：矛盾、覆盖缺口、未核实的载荷性论断、方向选择；微观可自纠项留给 agent 自己收敛。用户只在离散检查点付出判断，省下的带宽用来抬高复杂度上限。

**2 · 交付可核验，由确定性护栏兜底**

数字逐个对源机检（PCN，零 LLM）· 图表由数据直出不经 LLM 复述 · 计算带输入/代码/结果的 sha256 溯源清单。「模型说得挺像」不算数——每个数字都要能回溯到源。仓库自带的[能力演示](#-验证部署)会**独立复算**一遍 agent 产出的每个数字，对不上就红。

**3 · 过程可见、可介入**

思考与工具调用流式外露 · 真停止（在安全点取消，工作线程一并终止）· 软中断插话 · 步数与成本预算闸。人能随时介入，是低频采样控制成立的前提。

## 🧱 平台与功能正交

平台（runtime / harness）领域无关，提供横切服务与统一承载契约；功能是可插拔单位，挂上即对 agent 可见。**平台是放大器的底座，放大发生在功能层。**

已落地两个 workflow 骨架——**有据写作**（检索密集：研究子树 + 写作子树）与**数据计算**（计算密集：异步长作业 + 计算图），加一个领域 plugin。骨架可复数是结构事实。

- 🧩 **组合代数** — `unit ⊂ capability ⊂ workflow` 单一注册表；capability 分 agent-facing（注入工具）与 building-block（编排原语）
- 💾 **workspace-as-state** — Mirage VFS 把文件夹 / Postgres / URL / git 挂进会话，产物落盘即单一真相
- 🤖 **多 agent 两路并存** — 确定性 fanout（有界 map-reduce）与动态 swarm（spawn + 软中断 + 共享计划）
- 🔍 **三粒度检索** — bge-m3 跨语言语义检索 + MMR + 关键词 + 原文精读
- 🔒 **纵深护栏** — 只读 SQL 中介、擦净 env 的计算沙箱、工具人审闸

> 本项目为 **Python 库 + CLI**，不含 HTTP 服务与 GUI 层。
>
> **诚实边界**：实践 2、3 有确定性机制背书、已测；实践 1（判断队列与人在环采样能否真正抬高复杂度上限）是本项目**唯一缺乏外部背书**的核心赌注，需要可证伪实验校准——机器侧消融已做，人评金标准尚缺。见 [architecture.md §6](docs/architecture.md)。

**详情见** → [docs/architecture.md](docs/architecture.md)（第一性原理：北极星、控制论地基、架构不变量）· [docs/platform.md](docs/platform.md)（功能承载机制）

---

## 🚀 快速开始

### 环境要求

| 依赖 | 版本 | 说明 |
|---|---|---|
| Python | ≥ 3.12 | 由 uv 管理，无需系统 Python |
| uv | ≥ 0.10 | 包与虚拟环境管理器 |
| PostgreSQL | 可选 | 仅指标库 / DB 挂载路径需要 |

### 安装

```bash
uv sync                      # 装引擎全套（agent/vfs/pg/geo/viz）
uv sync --extra dev          # 追加开发依赖（pytest/ruff/mypy）
uv sync --extra embed        # 追加 bge-m3 语义检索（torch，体积大）
```

### 配置

```bash
cp .env.example .env         # 填入至少一个 provider 的 API key
```

### 运行

```bash
# 交互式多轮会话（流式、工具可见、可续跑）
uv run agentic-studio repl --session demo

# 单发对话（'/能力 @plugin 需求' 约定；-c 指定挂哪些能力）
uv run agentic-studio write -c python-exec,plotting "算出斐波那契前 20 项并画成折线图"

# 深度研究：主题 → 带引用的多节报告
uv run agentic-studio research "<你的研究主题>" --corpus ./papers

# 有据写作：领域 plugin + scope JSON，一次性产出简报
uv run agentic-studio brief <plugin 名> --scope '{"...":"..."}'   # 键见该 plugin 的 scope schema

# 动态多 agent：coordinator 自行派生子 agent 协作
uv run agentic-studio swarm "<需要拆解并行的任务>" -c python-exec,plotting

uv run agentic-studio sessions      # 列举持久会话
uv run agentic-studio --help        # 全部子命令
```

默认模型 `deepseek:deepseek-v4-flash`；用 `-m` 切换（如 `-m anthropic:claude-opus-4-8`）。

---

## ✅ 验证部署

部署完先跑这三层，从不花钱到花钱、从假数据到真链路。**每层都有明确的退出码**，可直接进 CI。

| 层 | 命令 | 花费 | 验什么 |
|---|---|---|---|
| ① 单测 | `uv run pytest -q` | 免费、零网络 | 272 项：契约、护栏、编排、swarm、模型目录、web provider |
| ② 联网冒烟 | `uv run python scripts/smoke_live.py` | ~$0.002 | 真实回合的**接口契约**：工具真执行、流式、记账、思考分流 |
| ③ 能力演示 | `uv run python scripts/demo_stock.py` | ~$0.075 | 端到端交付 + **数字独立复算** |

### ① 单测（硬门，应全绿）

```bash
uv sync --extra dev
uv run pytest -q          # 期望：272 passed
```

零网络、不调 LLM，无需任何 API key。

### ② 联网冒烟（需 API key）

```bash
uv run python scripts/smoke_live.py                    # 默认模型
uv run python scripts/smoke_live.py --effort high      # 严格断言思考外露
uv run python scripts/smoke_live.py --effort off       # 验思考总闸（应无思考分片）
```

跑一个真实回合，逐项断言并打印实测值：

```
[ OK ] 回合跑通（有 agent_end，无 error）      事件 = {'turn_start': 1, 'reasoning_delta': 46, ...}
[ OK ] 工具真的执行了（文件落盘且内容正确）           answer.txt → '42'
[ OK ] 工具参数流式可见（tool_args 增量）         20 片 → {"file_path": "/answer.txt", ...}
[ OK ] 正文正确（认出 2×3×7）                 42 的质因数分解是 2 × 3 × 7。
[ OK ] 用量/成本已记账                       usage 事件 = 1
[ OK ] 思考不混进正文（分流干净）                  reasoning 与 text 分属不同事件流
结论：全部通过
```

退出码 0=全通过、1=有失败。`.env` 里没有该模型的 key 时自动跳过（退出码 0），故可无条件放进 CI。

> **为什么必须有这一层**：`pytest` 全是 hermetic 的假消息，测不出接口契约。真实事故——思考外露的 13 条单测全绿，而真实链路上 `langchain-openai` 明文丢弃第三方非标字段 `reasoning_content`，该功能对 DeepSeek 从未生效过。

### ③ 能力演示（需 API key）

```bash
uv run python scripts/demo_stock.py                            # 默认 NVDA，近 6 个月
uv run python scripts/demo_stock.py --ticker AAPL --months 12
uv run python scripts/demo_stock.py -m deepseek:deepseek-v4-flash   # 更省
```

一句话需求 → agent 在一个回合里自主编排：`run_python`（装 yfinance、拉真实日线、算涨跌幅/波动率/均线）→ `web_search`（近期新闻 + 来源）→ `render_chart`（写 plotly 代码执行产 figure）→ `write_file`（汇总 `report.md`）。

**关键在最后一步**——脚本会**独立复算**：自己重拉行情、不看 agent 的脚本，逐项比对它写进 `metrics.json` 的每个数字：

```
  字段                             报告值          独立复算   结论
  pct_change                   17.99         17.99   一致
  annual_volatility           0.3864        0.3864   一致
  latest_ma20                 206.82        206.82   一致
  ...
  数字护栏：11/11 项与独立复算一致
```

对不上就红、退出码 1。这不只是演示，也是一条**诚实性回归**：曾抓到 agent 在总结里声称产出了 `metrics.json` 而实际没写——只读 agent 的自述永远发现不了。

全程**思考与工具调用实时可见**（`💭` 是模型的思考，`🔧` 后面跟着流式吐出的工具参数），可以直接看到它在想什么、正准备跑什么代码：

```
  💭 Step 1: 拉 NVDA 近 6 个月日线，按给定口径算指标并单行 print JSON…

  [ 1] 🔧 run_python  {"code": "import json\nimport pandas as pd\nimport yfinance as yf\n\ndf = …
       ✓ 完成
  [ 2] 🔧 write_file  {"file_path": "/metrics.json", "content": "{\"start_date\": \"2026-02-09\" …
       ✓ 完成
```

参考量级：flash 约 4 次工具调用 / $0.006，v4-pro 约 12 次 / $0.076。没配联网 key 时自动跳过新闻步，其余照跑。用 `--effort high` 让它多想一点。

> 取数口径（`auto_adjust=True` 复权）在提示词里**钉死**了——复算只比数字不比方法的话，agent 换个口径就会被误判成「数字不符」，**误报比不检查更糟**。

**详情见** → [docs/engineering.md §6](docs/engineering.md)（三层测试的分工与边界）

---

## 📚 架构

```mermaid
%%{init: {"theme":"base","themeVariables":{
  "fontFamily":"ui-sans-serif, system-ui, -apple-system, 'Segoe UI', 'PingFang SC', 'Microsoft YaHei', sans-serif",
  "fontSize":"13px",
  "primaryColor":"#fafafa",
  "primaryTextColor":"#27272a",
  "primaryBorderColor":"#d4d4d8",
  "lineColor":"#a1a1aa",
  "secondaryColor":"#f4f4f5",
  "tertiaryColor":"#ffffff",
  "clusterBkg":"#ffffff",
  "clusterBorder":"#e4e4e7",
  "edgeLabelBackground":"#ffffff"
}}}%%
flowchart TB
    subgraph Entry["🚪 入口层"]
        CLI["⌨️ cli.py<br/>repl / write / brief / research / swarm"]
    end

    subgraph Assembly["🧱 装配层"]
        BUILD["🔧 session/build.py<br/>SessionSpec → SessionEngine"]
        REG[("📇 UnitRegistry<br/>capability · workflow · plugin")]
    end

    subgraph Orch["🎼 编排层 workflows/"]
        GW["📝 grounded-writing<br/>研究子环 → 写作微环"]
        DC["🧮 data-compute<br/>长作业 + 计算图"]
        CR["💬 chat_runtime<br/>通用对话外壳"]
    end

    subgraph Blocks["♻️ building-block 原语"]
        B1["🔁 research-loop"]
        B2["🌳 recursive-fanout"]
        B3["✍️ writing-microloop"]
        B4["🔢 number-check"]
    end

    subgraph Infra["⚙️ infra/ —— 唯一可 import 三方 agent 库的层"]
        ENG{{"🧠 DeepAgentsSession<br/>deepagents on LangGraph"}}
        MW["🎛️ 中间件<br/>软中断 · 人审闸 · 上下文卸载 · prompt cache"]
        SWARM["🐝 swarm/<br/>spawn 树 · 共享计划 · worktree"]
        VFS["📂 StudioBackend<br/>Mirage VFS"]
    end

    subgraph Ext["🌐 外部资源"]
        LLM["🤖 LLM provider<br/>DeepSeek · Anthropic · OpenAI"]
        PG[("🐘 PostgreSQL<br/>MetricStore 只读中介")]
        WEB["🔎 Web<br/>Jina · Tavily"]
        FS[("🗃️ 语料 / shapefile<br/>本地文件")]
    end

    WS[/"📦 workspace（会话隔离）<br/>/corpus /db /loaded /outputs · trajectory.jsonl"/]

    CLI --> BUILD
    BUILD --> REG
    REG --> Orch
    BUILD ==> ENG
    Orch --> Blocks
    Orch ==> ENG
    ENG --- MW
    ENG --> SWARM
    ENG --> VFS
    VFS ==> WS
    ENG -->|"推理"| LLM
    VFS -.->|"挂载"| PG
    VFS -.->|"挂载"| FS
    ENG -.->|"检索"| WEB
    ENG -->|"SessionEvent 流"| CLI

    classDef default fill:#ffffff,stroke:#94a3b8,color:#0f172a
    classDef entry   fill:#fffbeb,stroke:#d97706
    classDef build   fill:#f5f5f4,stroke:#78716c
    classDef flow    fill:#ecfeff,stroke:#0891b2
    classDef engine  fill:#d1fae5,stroke:#059669
    classDef store   fill:#f7fee7,stroke:#65a30d
    classDef ext     fill:#fef3c7,stroke:#ca8a04
    class CLI entry
    class BUILD,REG build
    class GW,DC,CR,B1,B2,B3,B4 flow
    class ENG,MW,SWARM,VFS engine
    class WS,FS,PG store
    class LLM,WEB ext
```

**两条不变量**

1. **隔离纪律** —— `deepagents / langgraph / mirage / docling` 只允许出现在 `infra/`，藏在 `SessionEngine` Protocol 之后。换掉底层 harness 不影响 `core/` 与业务层。
2. **能力可见性** —— agent 只访问能力级动作；实现细节不得注册为 tool。挂载即可见，无需重建引擎。

**两根正交主轴** —— 承载（`unit ⊂ capability ⊂ workflow`）与执行（声明式↔涌现式 × 单 agent/fanout/swarm）独立变化：同一份能力既可声明式跑确定性 fanout，也可涌现式让内部能力自主 spawn。

**详情见** → [docs/platform.md](docs/platform.md)（两轴、契约、注册表、权限围栏）· [docs/engineering.md](docs/engineering.md)（as-built 模块清单与落点）· [docs/multi-agent.md](docs/multi-agent.md)（fanout 与 swarm）

---

## 🧩 内置单位

| 名称 | 类型 | 面向 agent | 说明 |
|---|---|---|---|
| `grounded-writing` | workflow | ✅ | 有据写作：证据驱动 + 引用 + 数字护栏 + 判断队列 |
| `data-compute` | workflow | ✅ | 数据计算：异步长作业 + 多分支/循环/检查点计算图 |
| `deepresearch` | workflow | ✅ | 深度研究：两阶段、文件化、带引用 |
| `research-loop` | capability | — | 研究子环：检索 → 核验 → curate 产证据 |
| `recursive-fanout` | capability | — | 递归 fanout：语料感知 planning + 确定性 merge |
| `writing-microloop` | capability | — | 写作微环：compose → expand → cite_check 自纠 |
| `number-check` | capability | — | 数字护栏（PCN）：逐数对源机检，零 LLM |
| `metric-query` | capability | ✅ | 指标库查询（MetricStore 安全中介，只读 + 白名单） |
| `plotting` | capability | ✅ | 对话内画图：`render_chart` 写 plotly 码直出 figure |
| `python-exec` | capability | ✅ | 会话私有 `.venv` 跑脚本、装依赖 |
| `compute` | capability | ✅ | 受控计算沙箱：擦净 env（无 DSN/密钥）+ 溯源清单 |
| `geoio` | capability | ✅ | 读 shapefile 几何/属性 + 确定性统计（需 `geo` extra） |
| `memory` | capability | ✅ | 分层记忆：`remember` / `recall` / `search_memory` |
| `skills` | capability | ✅ | 自扩展：运行期自造 / 加载 / 卸载会话 skill |
| `compaction` | capability | ✅ | 上下文压缩：进展落 `/progress.md` 可续跑检查点 |
| *（领域 plugin）* | plugin | ✅ | 放在 `skills/<名>/`：SKILL.md + outline / datasource / scope schema，把骨架填成某个领域的形态 |

---

## 📁 项目结构

```
agentic-studio/
├── agentic_studio/
│   ├── cli.py              # 唯一入口：info/chat/research/repl/write/brief/swarm/sessions
│   ├── core/               # 纯数据契约（Pydantic），不 import 任何 infra
│   ├── infra/              # 适配层：deepagents/langgraph/mirage/docling 仅在此出现
│   │   ├── research/       #   研究原语（子环 · 递归 fanout）
│   │   ├── writing/        #   写作原语（微环 · figures/tables 渲染）
│   │   ├── swarm/          #   动态多 agent（registry · runtime · plan · worktree）
│   │   ├── corpus/         #   三粒度检索（bge-m3 · MMR · 关键词 · read_doc）
│   │   └── data/           #   MetricStore 安全取数中介
│   ├── workflows/          # 每个 workflow 私有的编排
│   ├── session/            # 装配：SessionSpec → SessionEngine
│   ├── skills/             # SKILL.md（能力 policy 与领域 plugin）
│   ├── prompts/            # 外置提示词
│   ├── grounding/          # PCN 数字核验协议
│   └── eval/               # 证伪 / 评测度量
├── docs/                   # 设计与实现文档（见 docs/README.md 导航）
├── scripts/experiments/    # 端到端实测与消融实验脚本
├── tests/                  # pytest，零网络
├── .env.example            # 环境变量模板
└── pyproject.toml
```

---

## ⚙️ 配置说明

### 环境变量（`.env`）

```bash
DEEPSEEK_API_KEY=           # 至少填一个（取决于 --model 的 provider）
ANTHROPIC_API_KEY=
OPENAI_API_KEY=
# DEEPSEEK_BASE_URL=        # 可选：DeepSeek 自定义端点

# 联网检索：三选一，用 AS_WEB_PROVIDER 切换（建 token 的步骤见 .env.example）
# AS_WEB_PROVIDER=cloudflare      # Kitesurf 真浏览器；需下面两个
# CLOUDFLARE_ACCOUNT_ID=
# CLOUDFLARE_API_TOKEN=
# JINA_API_KEY=                   # jina（默认 provider）
TAVILY_API_KEY=                   # tavily
```

**联网 provider**（`research` 默认开；`chat` / `write` / `repl` 用 `--web` 开）：

| provider | 需要 | 搜索槽 | 读取槽 | 独有增量 |
|---|---|---|---|---|
| `jina`（默认） | `JINA_API_KEY` | s.jina.ai | r.jina.ai（无 key 也能用） | — |
| `cloudflare` / `kitesurf` | `CLOUDFLARE_ACCOUNT_ID` + `CLOUDFLARE_API_TOKEN` | 浏览 DuckDuckGo 结果页 | Kitesurf 渲染后转 markdown | `web_extract`（`/json` 结构化抽取）；**JS 渲染页也能读** |
| `tavily` | `TAVILY_API_KEY` | TavilySearch | TavilyExtract | — |

> 2026-08 起免费无 key 的路子基本没了：Jina 搜索端点已强制鉴权（无 key 401），Brave 免费额度
> 已于 2 月取消。缺 key 的 provider 会在**装配期**告警并退回 jina，不会等到 agent 跑一半才吃 401。
> token 怎么建、免费额度多少，见 [`.env.example`](.env.example)。

运行期开关（均有安全默认；坏值回落到默认，闸门始终在位）：

| 变量 | 默认 | 作用 |
|---|---|---|
| `AS_WORKSPACE_ROOT` | `./.workspaces` | 会话工作区根目录 |
| `AS_MAX_STEPS` | `60` | 每回合图步数硬顶（预算闸） |
| `AS_MAX_COST_USD` | 无 | 会话累计成本上限，超额拒绝开新回合 |
| `AS_APPROVAL` | off | 审批模式：所有工具执行前经人审闸 |
| `AS_EFFORT` | 用目录档 | 思考深度总闸：`off`/`none` 关思考，或档位名 |
| `AS_SHOW_THINKING` | on | 终端是否显示思考（`0`/`off` 只关显示，不省钱） |

思考深度三级优先：**代码显式参数 > `AS_EFFORT` > `catalog.py` 每模型默认**。

**详情见** → [docs/engineering.md §3.7](docs/engineering.md)（模型解析与思考档）· [§3.8](docs/engineering.md)（联网检索两个槽）

### 可选依赖（extras）

| extra | 内容 | 用途 |
|---|---|---|
| `agent` | deepagents · langchain · langchain-deepseek | agent 引擎（默认装） |
| `vfs` | mirage-ai | 虚拟文件系统（默认装） |
| `pg` | asyncpg · psycopg | Postgres 挂载与指标库（默认装） |
| `geo` | pyogrio · shapely | 读 shapefile（默认装） |
| `viz` | matplotlib · seaborn | 确定性图表渲染（默认装） |
| `embed` | sentence-transformers · torch | bge-m3 跨语言语义检索（按需） |
| `doc` | docling | 文档对象模型（按需） |
| `dev` | pytest · ruff · mypy | 开发（按需） |

---

## 🛠️ 开发

```bash
uv sync --extra dev
uv run pytest -q                  # 硬门，应全绿
uv run ruff check agentic_studio
uv run mypy agentic_studio
```

> 测试是硬门；`ruff` / `mypy` 尚有存量告警，未纳入 CI 门槛。
>
> Windows 上若 `.venv` 里的 python 变成死壳，用 `uv venv --python 3.13.12 --clear` 重建后再 `uv sync --extra dev`。

**详情见** → [docs/engineering.md](docs/engineering.md)（as-built 实现现状、已知限制与技术债）· [docs/roadmap.md](docs/roadmap.md)（待建项与优先级）

---

## 🔗 技术栈

| 库 | 版本 | 用途 |
|---|---|---|
| deepagents | 0.6.7 | agent harness（pin `<0.7`，0.7 仅 alpha） |
| langgraph | latest | 图执行与 `SqliteSaver` 持久检查点 |
| langchain-anthropic | latest | Anthropic 适配（adaptive thinking + effort） |
| langchain-deepseek | 1.1 | DeepSeek V4 适配；裸 `ChatOpenAI` 会丢弃 `reasoning_content` |
| mirage-ai | latest | 会话隔离虚拟文件系统 |
| pydantic | ≥ 2.7 | `core/` 数据契约 |
| typer + rich | ≥ 0.12 / ≥ 13 | CLI 与终端渲染 |
| sentence-transformers | ≥ 3.0 | bge-m3 语义向量（`embed` extra，cu128 源） |
| psycopg / asyncpg | latest | 只读 SQL 中介与 VFS 挂载 |
| matplotlib / seaborn | ≥ 3.8 / ≥ 0.13 | 确定性图表渲染 |

---

## 🗺️ 文档导航

| 文档 | 内容 | 适用读者 |
|---|---|---|
| [architecture.md](docs/architecture.md) | 设计依据：北极星指标、控制论地基、架构不变量 | 想理解「为什么这么设计」 |
| [platform.md](docs/platform.md) | 平台如何承载功能：两根正交主轴、统一契约与注册表、执行模式、权限围栏 | 要新增能力或 plugin |
| [engineering.md](docs/engineering.md) | 实现现状（as-built）：代码分层、模块清单、子系统、CLI、**三层测试**、依赖、技术债 | 要改代码 |
| [multi-agent.md](docs/multi-agent.md) | 多 agent 组织：确定性 fanout 与动态 swarm 并存 | 要做并行/协作任务 |
| [roadmap.md](docs/roadmap.md) | 待建项与优先级 | 要排期 |
| [validation-experiments.md](docs/validation-experiments.md) | 用真实数据让「特色」自证的消融实验设计 | 要验证有效性 |

首次阅读：architecture → platform → engineering。只改某个子系统时直接查 engineering 对应章节。
完整导航见 [docs/README.md](docs/README.md)。

---

## 🙏 致谢

本项目站在这些开源项目的肩膀上。「不重造基础设施」是明确的架构纪律（architecture.md 不变量 8）——会话、VFS、文档模型、模型适配、checkpoint 全部交给它们，自造范围只限差异化部分。

**Agent 运行时**

| 项目 | 许可 | 在本项目里承担什么 |
|---|---|---|
| [deepagents](https://github.com/langchain-ai/deepagents) | MIT | agent harness：工具循环、中间件、skill 加载 |
| [LangGraph](https://github.com/langchain-ai/langgraph) | MIT | 图执行与 `SqliteSaver` 持久检查点 |
| [LangChain](https://github.com/langchain-ai/langchain) | MIT | 模型适配层（`-anthropic` / `-openai` / `-deepseek`） |
| [langchain-tavily](https://github.com/tavily-ai/langchain-tavily) | MIT | Tavily 检索 provider |
| [Mirage](https://github.com/strukto-ai/mirage) | Apache-2.0 | 会话隔离虚拟文件系统（workspace-as-state 的地基） |
| [Docling](https://github.com/docling-project/docling) | MIT | 文档对象模型 |
| [MCP](https://github.com/modelcontextprotocol) | MIT | 工具挂载协议（本项目实现了同步 stdio 客户端） |

**数据 · 计算 · 出图**

| 项目 | 许可 | 承担什么 |
|---|---|---|
| [Plotly](https://github.com/plotly/plotly.py) | MIT | `render_chart` 的交互式 figure（数据直出） |
| [Matplotlib](https://github.com/matplotlib/matplotlib) · [seaborn](https://github.com/mwaskom/seaborn) | PSF-like / BSD-3 | 简报图表的确定性 PNG 渲染 |
| [NumPy](https://github.com/numpy/numpy) · [pandas](https://github.com/pandas-dev/pandas) | BSD-3 | 计算骨架的数值与表格底座 |
| [psycopg](https://github.com/psycopg/psycopg) | LGPL-3.0 | MetricStore 安全取数中介（同步只读） |
| [asyncpg](https://github.com/MagicStack/asyncpg) | Apache-2.0 | Postgres 挂进 VFS |
| [pyogrio](https://github.com/geopandas/pyogrio) · [Shapely](https://github.com/shapely/shapely) | MIT / BSD-3 | 读 shapefile（背后是 GDAL 与 GEOS） |
| [sentence-transformers](https://github.com/UKPLab/sentence-transformers) · [BGE-M3](https://github.com/FlagOpen/FlagEmbedding) | Apache-2.0 / MIT | 跨语言语义检索 |
| [PyTorch](https://github.com/pytorch/pytorch) | BSD-3 | 向量推理后端 |
| [yfinance](https://github.com/ranaroussi/yfinance) | Apache-2.0 | 能力演示里的真实行情数据 |

**工程底座**

| 项目 | 许可 | 承担什么 |
|---|---|---|
| [Pydantic](https://github.com/pydantic/pydantic) | MIT | `core/` 的全部数据契约 |
| [Typer](https://github.com/fastapi/typer) · [Rich](https://github.com/Textualize/rich) | MIT | CLI 与终端渲染（思考/工具流的可见性靠它） |
| [httpx](https://github.com/encode/httpx) | BSD-3 | HTTP 客户端 |
| [uv](https://github.com/astral-sh/uv) · [Hatch](https://github.com/pypa/hatch) | MIT/Apache-2.0 | 依赖管理与构建；会话私有 `.venv` 也由 uv 拉起 |
| [Ruff](https://github.com/astral-sh/ruff) · [pytest](https://github.com/pytest-dev/pytest) · [mypy](https://github.com/python/mypy) | MIT | lint / 测试 / 类型检查 |
| [python-dotenv](https://github.com/theskumar/python-dotenv) · [PyYAML](https://github.com/yaml/pyyaml) | BSD-3 / MIT | 配置与 SKILL/outline 解析 |

模型与服务：[DeepSeek](https://api-docs.deepseek.com/) · [Anthropic Claude](https://docs.claude.com/) · [OpenAI](https://platform.openai.com/docs) · [Jina Reader](https://jina.ai/reader/) · [Tavily](https://tavily.com/) · [Cloudflare Browser Run / Kitesurf](https://developers.cloudflare.com/browser-run/kitesurf/)（Kitesurf 自身构建于 [Blitz](https://github.com/DioxusLabs/blitz)、Firefox 的 [Stylo](https://github.com/servo/stylo) 与 [Boa](https://github.com/boa-dev/boa)）。

> 许可证一列按各项目元数据填写，仅供快速参考；分发前请以各自仓库的 LICENSE 为准。

---

## 📄 许可证

[Apache License 2.0](LICENSE) · Made by **Tsaiyber**
