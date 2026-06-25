import { lazy, Suspense, useEffect, useState } from "react";

// 懒加载 plotly（用到图才下载）。
const PlotView = lazy(() => import("./PlotView").then((m) => ({ default: m.PlotView })));
const ENGINE = "http://127.0.0.1:8765";

interface Figure {
  data?: unknown[];
  layout?: Record<string, unknown>;
}

// 从 render_chart 结果文本里取 figures/*.plotly.json 路径。
export function chartPath(result?: string): string | null {
  const m = (result ?? "").match(/figures\/[\w.\-]+\.plotly\.json/);
  return m ? m[0] : null;
}

// 拉取工作区里的 Plotly figure JSON 文件并内联渲染（render_chart 产物 / 报告里的 .plotly.json 图链接）。
export function ChartFromFile({ sessionId, path }: { sessionId: string; path: string }) {
  const [figure, setFigure] = useState<Figure | null>(null);
  const [err, setErr] = useState(false);
  useEffect(() => {
    let active = true;
    fetch(`${ENGINE}/sessions/${sessionId}/files?path=${encodeURIComponent(path)}`)
      .then((r) => r.json())
      .then((d) => {
        if (active && d.type === "text") setFigure(JSON.parse(d.text));
        else if (active) setErr(true);
      })
      .catch(() => active && setErr(true));
    return () => {
      active = false;
    };
  }, [sessionId, path]);
  const fname = path.split("/").pop()?.replace(/\.plotly\.json$/i, "") || "chart";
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
