import { HttpAgent } from "@ag-ui/client";
import { CopilotChat, CopilotKitProvider } from "@copilotkit/react-core/v2";
import "@copilotkit/react-core/v2/styles.css";
import "./copilot-theme.css"; // 在 cpk 样式之后引入，覆写其语义变量对齐本应用调性
import { useEffect, useMemo, useState } from "react";

import { Resources } from "./Resources";
import type { Usage } from "./StatusBar";
import {
  makeRenderChartRenderer,
  plotRenderer,
  subAgentRenderer,
  toolCardRenderer,
} from "./toolRenderers";

const AGENT_ID = "agenticStudio";
const ENGINE = "http://127.0.0.1:8765";

export function ChatPane({
  sessionId,
  onRunningChange,
  onUsage,
}: {
  sessionId: string;
  onRunningChange?: (running: boolean) => void;
  onUsage?: (u: Usage) => void;
}) {
  // 自管 AG-UI agent，直连 /agui（无 Node runtime）。memo 一次，threadId 随会话切换。
  const agent = useMemo(() => new HttpAgent({ url: `${ENGINE}/agui` }), []);
  const [resOpen, setResOpen] = useState(false);

  // #1 运行态：订阅 agent 的 run 生命周期 → 上报给 App（运行中禁切会话/起新会话）。
  // 同会话内"发送"由 CopilotChat 自管 isRunning 已 gate（运行时发送键变停止键）。
  useEffect(() => {
    onRunningChange?.(agent.isRunning);
    const sub = agent.subscribe({
      onRunStartedEvent: () => onRunningChange?.(true),
      onRunFinishedEvent: () => onRunningChange?.(false),
      onRunFailed: () => onRunningChange?.(false),
      // 引擎回合末 usage 事件（后端观测/成本闭环）→ 状态栏（参考 Codex/Claude Code）
      onCustomEvent: ({ event }) => {
        if (event?.name === "usage" && event.value && onUsage) {
          onUsage(event.value as Usage);
        }
      },
    });
    return () => sub.unsubscribe();
  }, [agent, onRunningChange, onUsage]);

  // 会话切换/打开：从引擎持久历史（/history，SqliteSaver 续跑态）灌入消息，让 CopilotChat 显示既往对话。
  useEffect(() => {
    let cancelled = false;
    fetch(`${ENGINE}/sessions/${sessionId}/history`)
      .then((r) => r.json())
      .then((d) => {
        if (cancelled) return;
        const msgs = (d.history ?? []).map(
          (m: { role: string; content: string }, i: number) => ({
            id: `${sessionId}-${i}`,
            role: m.role,
            content: m.content,
          }),
        );
        agent.setMessages(msgs);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [sessionId, agent]);

  // 组织 workspace：挂进 composer 的「+」(AddMenuButton) 原生工具菜单，打开资源弹窗。
  const toolsMenu = useMemo(
    () => [{ label: "＋ 组织 workspace（挂载文件夹 / DB / URL / git）", action: () => setResOpen(true) }],
    [],
  );

  // render_chart 内联渲染器需 sessionId 拉取图文件 → 随会话 memo。
  const renderers = useMemo(
    () => [makeRenderChartRenderer(sessionId), plotRenderer, subAgentRenderer, toolCardRenderer],
    [sessionId],
  );

  return (
    <CopilotKitProvider
      agents__unsafe_dev_only={{ [AGENT_ID]: agent }}
      renderToolCalls={renderers}
    >
      <main className="panel center">
        <CopilotChat agentId={AGENT_ID} threadId={sessionId} input={{ toolsMenu }} />
      </main>

      {resOpen && (
        <div className="modal-scrim" onClick={() => setResOpen(false)}>
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            <div className="modal-head">
              组织 workspace
              <button className="mini" onClick={() => setResOpen(false)}>
                ✕
              </button>
            </div>
            <Resources sessionId={sessionId} />
          </div>
        </div>
      )}
    </CopilotKitProvider>
  );
}
