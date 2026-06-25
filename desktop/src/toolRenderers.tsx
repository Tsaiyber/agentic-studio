import { defineToolCallRenderer } from "@copilotkit/react-core/v2";
import { z } from "zod";

import { PlotView } from "./PlotView";

// plot(figure) → Plotly 图（生成式 UI，专用渲染器，优先于通配）。
export const plotRenderer = defineToolCallRenderer({
  name: "plot",
  args: z.object({ figure: z.any() }),
  render: ({ args }) => (
    <div className="inline-plot">
      {args && args.figure ? <PlotView figure={args.figure} /> : <div className="dim">绘制中…</div>}
    </div>
  ),
});

const prefixLines = (s: string, p: string): string =>
  String(s)
    .split("\n")
    .map((l) => p + l)
    .join("\n");

// 一行摘要：取最显著的参数（命令/路径/查询）作收起态预览。
function summaryOf(a: Record<string, unknown>): string {
  const v = a.command ?? a.file_path ?? a.path ?? a.query ?? a.pattern ?? a.description;
  return typeof v === "string" ? v : "";
}

// 工具参数（展开态）：edit 类 diff；单一显著参数直显；其余 JSON。
function ToolArgs({ args }: { args: Record<string, unknown> }) {
  if (typeof args.old_string === "string" && typeof args.new_string === "string") {
    return (
      <div className="tool-diff">
        {typeof args.file_path === "string" && <div className="tool-arg-path">{args.file_path}</div>}
        <pre className="diff-old">{prefixLines(args.old_string, "- ")}</pre>
        <pre className="diff-new">{prefixLines(args.new_string, "+ ")}</pre>
      </div>
    );
  }
  const primary = args.command ?? args.file_path ?? args.path ?? args.query ?? args.pattern;
  if (typeof primary === "string" && Object.keys(args).length <= 2) {
    return <pre className="tool-arg-line">{primary}</pre>;
  }
  return <pre className="tool-args-json">{JSON.stringify(args, null, 2)}</pre>;
}

// 通配工具卡（可折叠，#2）：收起=名+一行摘要+状态；展开=参数+结果。默认收起。
function ToolCard({ name, args, result }: { name: string; args: unknown; result?: string }) {
  const done = result != null;
  const a = (args && typeof args === "object" ? args : {}) as Record<string, unknown>;
  const sum = summaryOf(a);
  return (
    <details className="tool-card">
      <summary className="tool-card-head">
        <span className="tool-name">{name}</span>
        {sum && <span className="tool-sum">{sum}</span>}
        <span className={`tool-status ${done ? "done" : "run"}`}>{done ? "✓" : "运行中…"}</span>
      </summary>
      {Object.keys(a).length > 0 && <ToolArgs args={a} />}
      {done && result !== "" && (
        <div className="tool-result">
          <pre>{result}</pre>
        </div>
      )}
    </details>
  );
}

// 子 agent 委派（task 工具）→ 专用可折叠卡（#2 + P4）。
function SubAgentCard({
  args,
  result,
}: {
  args: { description?: string; subagent_type?: string };
  result?: string;
}) {
  const done = result != null;
  return (
    <details className="subagent-card">
      <summary className="subagent-head">
        <span className="subagent-badge">
          子 agent{args?.subagent_type ? ` · ${args.subagent_type}` : ""}
        </span>
        {args?.description && <span className="tool-sum">{args.description}</span>}
        <span className={`tool-status ${done ? "done" : "run"}`}>{done ? "✓" : "运行中…"}</span>
      </summary>
      {args?.description && <div className="subagent-task">{args.description}</div>}
      {done && result !== "" && (
        <div className="tool-result">
          <pre>{result}</pre>
        </div>
      )}
    </details>
  );
}

export const subAgentRenderer = defineToolCallRenderer({
  name: "task",
  args: z
    .object({ description: z.string().optional(), subagent_type: z.string().optional() })
    .passthrough(),
  render: ({ args, result }) => <SubAgentCard args={args} result={result as string | undefined} />,
});

// 通配渲染器（name:"*"）：除 plot/task 外的所有工具走可折叠结构化卡片。
export const toolCardRenderer = defineToolCallRenderer({
  name: "*",
  render: ({ name, args, result }) => (
    <ToolCard name={name} args={args} result={result as string | undefined} />
  ),
});
