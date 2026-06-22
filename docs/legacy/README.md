# legacy 文档（历史归档）

这里是 2026-06-22 文档重写前的旧设计文档。**它们不再是现行架构的依据**——保留是为了论证血脉与可追溯，新读者请看 `docs/` 根目录下的现行文档（导航见 [`../README.md`](../README.md)）。

| 文件 | 原角色 | 为何归档 |
|---|---|---|
| `architecture.md` (v2.0) | 第一性原理 + grounded-write | 控制论地基仍成立（已并入新 `architecture.md`）；但「单一能力 grounded-write」不变量已被多能力平台超越（文档自身 2026-06-21 已标注），半篇产品论证过时 |
| `harness.md` (v0.4) | 通用 harness 平台设计 | 内容已重写并入新 `platform.md` |
| `engineering.md` | as-built（§13 三层、§15 平台扩建） | 已重写并入新 `engineering.md` |
| `architecture-v03.mmd` | 旧架构图源 | 与旧 architecture.md 配套 |

重写动机：三份旧文档有**时序断层**——`architecture.md` 半篇（grounded-write 作为唯一能力）已被推翻但仍在正文，读者要靠日期戳判断哪条作数。新体系是一条主线 `architecture（为什么）→ platform（平台）→ engineering（实现）`，无断层。

旧文档里被新文档引用过的实验数据、选型论证、参考项目辨析（§18-19）仍有价值，按需回这里查。
