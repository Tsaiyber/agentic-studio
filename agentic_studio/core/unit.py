"""功能承载契约(harness.md §6/§7)—— 平台承载功能的统一声明 + 注册表。

平台对外的承载单位是**功能(Unit)**:capability / workflow / plugin 共用一份 `UnitManifest`,
以 `kind` 区分。这替掉历史上两套机制(`core.workflow.WorkflowRegistry` 与
`workflows.chat_runtime.CAPABILITY_TOOLSETS`,迁移见 §29/§30)。

分层(契约层与装配态两层切法):
- `UnitManifest`(Pydantic,**可序列化**):声明层,进 registry / `.session.json`;**不持 Callable**。
- `UnitRegistry` / `UnitEntry`(dataclass,装配态):把 manifest 绑定到**工厂**(产工具/工序/子图)。

纯 Pydantic + dataclass,零 infra 依赖(工厂在装配层注入,core 不 import infra)。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class UnitKind(StrEnum):
    CAPABILITY = "capability"  # 一组工具 + prompt 片段 + 资源(原子或带内部环)
    WORKFLOW = "workflow"      # 编排单位(组合 capability;scripted 时带私有子图)
    PLUGIN = "plugin"          # 领域包,作 provider(注册/派生其它功能 + 知识)


class ExecutionMode(StrEnum):
    """自治档(§12)。默认 autonomous;强约束任务声明 guarded/scripted。"""

    AUTONOMOUS = "autonomous"  # 涌现,无预定义;agent 自主 plan/调用/委派
    GUARDED = "guarded"        # 涌现 + 强制工序(深度/policy)+ 有界 fanout、禁裸 spawn
    SCRIPTED = "scripted"      # 私有 langgraph 子图,固定拓扑/停止条件


class ResourceNeed(BaseModel):
    """功能所需的平台服务资源(§6/§13);懒建,关闭器登记进会话 closers。"""

    kind: str                  # "db" | "corpus" | "vfs"
    ref: str                   # db: dsn_env / corpus: 路径 / vfs: 挂载点
    mode: str = "read"         # "read" | "rw"


class UnitManifest(BaseModel):
    """功能承载的统一契约(§6)。可序列化;平台只认这份,不关心功能内部实现。"""

    name: str                                  # 唯一名,= 用户可见 /name
    kind: UnitKind
    version: str = "0.1.0"
    description: str = ""
    execution_mode: ExecutionMode = ExecutionMode.AUTONOMOUS  # 自治档(§12)
    agent_facing: bool = True  # True=工厂产 agent 工具(叶子能力/workflow driver);
    #                            False=building-block 编排原语(供 workflow 组合,不注入为 agent tool,
    #                            守不变量 9;见 docs/refactor-capability-decomposition.md §2.1)

    # —— 承载声明(平台据此装配)——
    tools: list[str] = Field(default_factory=list)            # 该功能提供的工具(capability)
    prompt_fragment: str | None = None                        # 注入系统提示的 policy 片段
    resources: list[ResourceNeed] = Field(default_factory=list)
    routing: str | None = None                                # 路由键(默认 = name)

    # —— 组合与派生 ——
    composes: list[str] = Field(default_factory=list)         # workflow:组合哪些 capability(§10)
    graph_factory: str | None = None                          # scripted 时的私有子图引用(§12)

    # —— plugin 作 provider ——
    provides: list[str] = Field(default_factory=list)         # plugin:注册/派生哪些功能(§11)
    targets: list[str] = Field(default_factory=list)  # plugin:注入哪些 workflow 骨架(§1)

    def routing_key(self) -> str:
        return self.routing or self.name


class SessionSpec(BaseModel):
    """会话装配规范(harness.md §21)。可序列化(进 .session.json),供 build 与续跑。"""

    session_id: str
    workspace_root: str
    units: list[str] = Field(default_factory=list)               # 挂哪些功能单位(名)
    plugins: list[str] = Field(default_factory=list)             # 挂哪些 plugin(领域)
    model: str = "deepseek:deepseek-v4-flash"
    db_specs: list[tuple[str, str]] = Field(default_factory=list)  # (alias, dsn)
    corpus_dir: str | None = None
    mounts: dict[str, str] = Field(default_factory=dict)  # 额外只读挂载：前缀→宿主路径（热加载）
    enable_web: bool = False
    allow_exec: bool = False   # execute shell 开关：默认禁(子进程可读 .env 密钥)，显式开
    title: str = ""
    created: str = ""          # 外部注入时间戳(脚本内不可 Date.now)


@dataclass
class UnitEntry:
    """装配态:manifest + 工厂。capability 工厂产工具/工序;scripted workflow 工厂产子图。"""

    manifest: UnitManifest
    factory: Callable[..., Any] | None = None
    origin: str = ""  # 来源(内置模块名 / plugin 名),用于派生溯源与可见性


@dataclass
class UnitRegistry:
    """全部功能单位的单一登记处(§7)。"""

    _units: dict[str, UnitEntry] = field(default_factory=dict)

    def register(
        self,
        manifest: UnitManifest,
        factory: Callable[..., Any] | None = None,
        *,
        origin: str = "",
        override: bool = False,
    ) -> None:
        """登记一个功能。

        override=True 用于**领域派生**(§11/决策 7):plugin 提供同名功能覆盖通用版,plugin 版优先。
        非 override 时同名报错(防意外撞名)。
        """
        if manifest.name in self._units and not override:
            raise ValueError(
                f"功能名重复:{manifest.name}(已由 {self._units[manifest.name].origin or '?'} 注册;"
                f"领域派生请用 override=True)"
            )
        self._units[manifest.name] = UnitEntry(manifest, factory, origin)

    def get(self, name: str) -> UnitEntry:
        if name not in self._units:
            raise KeyError(f"未知功能 '{name}'。已注册:{', '.join(self._units) or '(空)'}")
        return self._units[name]

    def list(self, kind: UnitKind | None = None) -> list[UnitManifest]:
        return [
            e.manifest for e in self._units.values()
            if kind is None or e.manifest.kind == kind
        ]

    def mountable(self) -> list[UnitManifest]:
        """可直接挂进会话（注入 agent 工具）的单位：叶子能力 + workflow driver。

        判据 = agent_facing ∧ 有工厂 ∧ 非 scripted。排除 building-block 编排原语
        （agent_facing=False，只能被 workflow 组合）与 scripted workflow（走私有子图引擎，
        非工具注入）。这是「用户能放进 capabilities 列表的名字」的单一真相。
        """
        return [
            e.manifest for e in self._units.values()
            if e.manifest.agent_facing
            and e.factory is not None
            and e.manifest.execution_mode is not ExecutionMode.SCRIPTED
        ]

    def validate_targets(self) -> list[str]:
        """校验每个 plugin 的 targets 均指向已注册的 workflow 骨架；返回问题列表(空=通过)。"""
        workflows = {m.name for m in self.list(UnitKind.WORKFLOW)}
        problems: list[str] = []
        for e in self._units.values():
            if e.manifest.kind is not UnitKind.PLUGIN:
                continue
            for t in e.manifest.targets:
                if t not in workflows:
                    problems.append(
                        f"plugin '{e.manifest.name}' 的 targets 指向未注册的 workflow '{t}'"
                    )
        return problems

    def names(self) -> list[str]:
        return list(self._units)

    def __contains__(self, name: str) -> bool:
        return name in self._units
