import Plotly from "plotly.js-dist-min";
import createPlotlyComponent from "react-plotly.js/factory";

const Plot = createPlotlyComponent(Plotly);

interface Figure {
  data?: unknown[];
  layout?: Record<string, unknown>;
}

// 渲染一张 Plotly 图（对话内联 或 数据面板产物）。
export function PlotView({ figure }: { figure: Figure }) {
  if (!figure || !figure.data || !figure.data.length) {
    return <div className="dim">（无图数据）</div>;
  }
  return (
    <Plot
      data={figure.data}
      layout={{ autosize: true, margin: { t: 32, r: 12, b: 36, l: 44 }, ...(figure.layout ?? {}) }}
      useResizeHandler
      style={{ width: "100%", height: 300 }}
      config={{ displaylogo: false, responsive: true }}
    />
  );
}
