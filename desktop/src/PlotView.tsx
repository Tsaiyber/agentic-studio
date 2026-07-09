import { Button } from "@astryxdesign/core/Button";
import Plotly from "plotly.js-dist-min";
import createPlotlyComponent from "react-plotly.js/factory";

const Plot = createPlotlyComponent(Plotly);

interface Figure {
  data?: unknown[];
  layout?: Record<string, unknown>;
}

// 客户端把 figure 离屏渲染导出为 PNG 下载（不依赖服务端 kaleido；照搬 SmartCrop 做法）。
export async function exportPlotlyPng(figure: Figure, filename = "chart"): Promise<void> {
  const gd = document.createElement("div");
  gd.style.cssText = "position:fixed;left:-10000px;top:0;width:1000px;height:600px;";
  document.body.appendChild(gd);
  try {
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    const P = Plotly as any;
    await P.newPlot(gd, figure.data ?? [], figure.layout ?? {}, { staticPlot: true });
    const url: string = await P.toImage(gd, { format: "png", width: 1000, height: 600, scale: 2 });
    const a = document.createElement("a");
    a.href = url;
    a.download = filename.endsWith(".png") ? filename : `${filename}.png`;
    document.body.appendChild(a);
    a.click();
    a.remove();
  } finally {
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    (Plotly as any).purge(gd);
    gd.remove();
  }
}

// 渲染一张 Plotly 图（对话内联 或 数据面板产物）。右上角「⤓ PNG」一键导出。
export function PlotView({ figure, filename = "chart" }: { figure: Figure; filename?: string }) {
  if (!figure || !figure.data || !figure.data.length) {
    return <div className="dim">（无图数据）</div>;
  }
  return (
    <div className="plot-wrap">
      <div className="plot-png">
        <Button
          label="⤓ PNG"
          variant="secondary"
          size="sm"
          onClick={() => exportPlotlyPng(figure, filename)}
        />
      </div>
      <Plot
        data={figure.data}
        layout={{ autosize: true, margin: { t: 32, r: 12, b: 36, l: 44 }, ...(figure.layout ?? {}) }}
        useResizeHandler
        style={{ width: "100%", height: 300 }}
        config={{
          displaylogo: false,
          responsive: true,
          toImageButtonOptions: { format: "png", scale: 2, filename },
        }}
      />
    </div>
  );
}
