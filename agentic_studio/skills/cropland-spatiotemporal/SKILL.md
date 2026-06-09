---
name: cropland-spatiotemporal
description: 生成「耕地时空演变简报」——按固定大纲，基于耕地指标数据库做有据写作（grounded-write）。当用户要写四川省耕地时空演变/数量·结构·空间·生态格局变化简报时使用。
version: 0.1
kind: grounded-write-plugin
---

# 耕地时空演变简报 plugin（grounded-write skill-set）

本 skill 是 **grounded-write 能力的一个领域 plugin**：把「写哪份简报」所需的领域知识打包——
**从哪取数（DB）、数据格式、大纲结构、文风**——供通用 grounded-write 引擎消费。

## 何时用
用户要生成/更新**四川省耕地时空演变简报**（耕地数量变化、人均、结构流向、空间格局、生态格局、原因分析）时。

## 渐进式资源（按需展开）
- **大纲 + 指标绑定**：[`outline.yaml`](./outline.yaml) —— 简报章节结构，每节声明所需数据指标（DB code）。这是“按大纲撰写”的模板。
- **文风**：[`style.md`](./style.md) —— 政务数据简报体，务实克制、数据锚定、术语规范。
- **数据来源**：耕地指标数据库 `smart_cropland_analytics`（PostgreSQL）。

## 数据获取（安全中介，**agent 不碰 SQL**）
取数**不经 agent 直连数据库**，而经安全中介层 `MetricStore`（`infra/data/metric_store.py`）：
- 只读连接（服务端 `default_transaction_read_only`），固定写死的具名查询，仅以**白名单**内的
  指标 code / 地区 / 年份作参数；无任意 SQL、无字符串拼接。
- 暴露两个取数原语：`series(code, region)`（某指标历年时序）、`by_region(code, year)`（某指标某年各市州）。
- 产物是**带出处的证据记录**（`[db:<code>@<region>]`），与语料证据同构，喂给 grounded-write。

可用指标 code 见库内 `raw_indicator_meta`(32) + `derived_indicator_meta`(21)，例：
`FARMLAND_AREA`(耕地面积)、`PADDY_FIELD_AREA`/`IRRIGATED_LAND_AREA`/`DRY_LAND_AREA`(二级类)、
`SLOPE_*_AREA`(坡度分级)、`FARMLAND_FRAGMENTATION`(破碎度)、`STABLE/UNSTABLE_FARMLAND_AREA`、
`INFLOW_FROM_*`/`OUTFLOW_TO_*`(流向)、`*_CHANGE`(年度变化量)。

## 撰写流程（grounded-write）
1. 读 `outline.yaml`，逐叶子节取其 `evidence` 规格 → 经 MetricStore 取证据（时序/分区）。
2. 按 `style.md` 文风，对每节做有据撰写：**只用证据中的数值**，载荷数字处标 `[证据id]`。
3. 证据缺口（如人均耕地缺人口数据）→ **明确标注、不杜撰**，入判断队列。
4. 装配：`[证据id]→[N]` 重编号 + 数据来源脚注，产出 `manuscript.md`。

## 对话执行：意图 → scope（agent policy）
用户在对话里提简报需求时：
1. **解析意图 → scope**：从话里抽出 **地区（可多个，支持对比）/ 年份区间 / 是否按市州下钻 / 关心哪些章节**。
   章节编号：1 数量变化、2 人均、3 结构流向、4 空间格局、5 生态格局、6 原因分析。
   用户没说的用合理默认（地区缺省=四川省；年份缺省=全部；章节缺省=全部）。
2. **数据存在性优先**：不确定某地区/层级（尤其区县）有无数据时，先调 `data_availability`。
   **数据只到「市（州）」级，无区县数据**；用户要区县时**如实告知"区县无数据，仅到市级"**，不要假装能做、不编造。
3. **执行**：调 `generate_brief` 按 scope 生成简报。
4. **如实汇报**：回报生成范围、产出路径、数据缺口/判断队列。诚实第一。
   **汇报正文只能引用 `generate_brief` 返回的简报正文**——逐字引用或忠实概述，**严禁自己改写、四舍五入或编造任何数字**（你脑中的数字一律不可信，只信工具返回的证据数字）。

### 约束
- 一次请求只对**真正需要的范围**调一次 `generate_brief`；不重复生成已生成的简报。
- 问到无数据地区（如区县）→ 只如实告知 + 给可行替代（如改用所属市），不要再去重跑别的简报。

## 硬约束
- 数值全部来自证据（DB 指标），**严禁编造或外推**未提供的数字。
- 缺数据宁可标注缺口，不要凑数。
