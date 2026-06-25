import { defineToolCallRenderer } from "@copilotkit/react-core/v2";
import { lazy, Suspense, useEffect, useState } from "react";
import { z } from "zod";

const ENGINE = "http://127.0.0.1:8765";

// #5 懒加载：plotly 很大，用到图才下载 → 缩小初始包、加快首屏。
const PlotView = lazy(() => import("./PlotView").then((m) => ({ default: m.PlotView })));

// plot(figure) → Plotly 图（生成式 UI，专用渲染器，优先于通配；对话内可交互）。
export const plotRenderer = defineToolCallRenderer({
  name: "plot",
  args: z.object({ figure: z.any() }),
  render: ({ args }) =>
    args && args.figure ? (
      <Suspense fallback={<div className="inline-plot dim">图表加载中…</div>}>
        <div className="inline-plot">
          <PlotView figure={args.figure} />
        </div>
      </Suspense>
    ) : (
      <div className="inline-plot dim">绘制中…</div>
    ),
});

// render_chart 的结果文本里取 figures/*.plotly.json 路径。
function chartPath(result?: string): string | null {
  const m = (result ?? "").match(/figures\/[\w.\-]+\.plotly\.json/);
  return m ? m[0] : null;
}

// 拉取 render_chart 产出的 figure JSON 文件并内联渲染。
function ChartFromFile({ sessionId, path }: { sessionId: string; path: string }) {
  const [figure, setFigure] = useState<{
    data?: unknown[];
    layout?: Record<string, unknown>;
  } | null>(null);
  const [err, setErr] = useState(false);
  useEffect(() => {
    let active = true;
    fetch(`${ENGINE}/sessions/${sessionId}/files?path=${encodeURIComponent(path)}`)
      .then((r) => r.json())
      .then((d) => {
        if (active && d.type === "text") setFigure(JSON.parse(d.text));
      })
      .catch(() => active && setErr(true));
    return () => {
      active = false;
    };
  }, [sessionId, path]);
  const fname = path.split("/").pop()?.replace(/\.plotly\.json$/, "") || "chart";
  if (err) return <div className="inline-plot dim">（图加载失败：{path}）</div>;
  if (!figure) return <div className="inline-plot dim">图表加载中…</div>;
  return (
    <Suspense fallback={<div className="inline-plot dim">图表加载中…</div>}>
      <div className="inline-plot">
        <PlotView figure={figure} filename={fname} />
      </div>
    </Suspense>
  );
}

// render_chart(code) → 执行产 figures/*.plotly.json → 拉取内联渲染（按会话注入 sessionId）。
export function makeRenderChartRenderer(sessionId: string) {
  return defineToolCallRenderer({
    name: "render_chart",
    args: z.object({ title: z.string().optional() }).passthrough(),
    render: ({ result }) => {
      const r = result as string | undefined;
      const path = chartPath(r);
      if (path) return <ChartFromFile sessionId={sessionId} path={path} />;
      if (r && r.includes("✗")) return <pre className="inline-plot-err">{r}</pre>;
      return <div className="inline-plot dim">画图中…</div>;
    },
  });
}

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
