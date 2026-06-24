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

// 工具参数：edit 类显示简易 diff；单一显著参数直接显示；其余折叠 JSON。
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
  return (
    <details className="tool-args">
      <summary>参数</summary>
      <pre>{JSON.stringify(args, null, 2)}</pre>
    </details>
  );
}

// 通配工具卡：任意 tool call 结构化渲染（名 / 状态 / 参数 / 结果）。
function ToolCard({
  name,
  args,
  result,
}: {
  name: string;
  args: unknown;
  result?: string;
}) {
  const done = result != null;
  const a = (args && typeof args === "object" ? args : {}) as Record<string, unknown>;
  return (
    <div className="tool-card">
      <div className="tool-card-head">
        <span className="tool-name">{name}</span>
        <span className={`tool-status ${done ? "done" : "run"}`}>{done ? "✓" : "…"}</span>
      </div>
      {Object.keys(a).length > 0 && <ToolArgs args={a} />}
      {done && result !== "" && (
        <details className="tool-result">
          <summary>结果</summary>
          <pre>{result}</pre>
        </details>
      )}
    </div>
  );
}

// 子 agent 委派（deepagents 的 task 工具）→ 专用卡片（P4，区别于普通工具）。
function SubAgentCard({
  args,
  result,
}: {
  args: { description?: string; subagent_type?: string };
  result?: string;
}) {
  const done = result != null;
  return (
    <div className="subagent-card">
      <div className="subagent-head">
        <span className="subagent-badge">
          子 agent{args?.subagent_type ? ` · ${args.subagent_type}` : ""}
        </span>
        <span className={`tool-status ${done ? "done" : "run"}`}>{done ? "✓" : "…"}</span>
      </div>
      {args?.description && <div className="subagent-task">{args.description}</div>}
      {done && result !== "" && (
        <details className="tool-result">
          <summary>子 agent 结果</summary>
          <pre>{result}</pre>
        </details>
      )}
    </div>
  );
}

export const subAgentRenderer = defineToolCallRenderer({
  name: "task",
  args: z
    .object({ description: z.string().optional(), subagent_type: z.string().optional() })
    .passthrough(),
  render: ({ args, result }) => (
    <SubAgentCard args={args} result={result as string | undefined} />
  ),
});

// 通配渲染器（name:"*"）：除 plot/task 外的所有工具走结构化卡片。
export const toolCardRenderer = defineToolCallRenderer({
  name: "*",
  render: ({ name, args, result }) => (
    <ToolCard name={name} args={args} result={result as string | undefined} />
  ),
});
