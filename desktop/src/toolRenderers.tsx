import { defineToolCallRenderer } from "@copilotkit/react-core/v2";
import { z } from "zod";

import { PlotView } from "./PlotView";

// 对话内联渲染器：agent 调 plot(figure) → 这里把 figure 渲成 Plotly 图（生成式 UI）。
export const plotRenderer = defineToolCallRenderer({
  name: "plot",
  args: z.object({ figure: z.any() }),
  render: ({ args }) => (
    <div className="inline-plot">
      {args && args.figure ? (
        <PlotView figure={args.figure} />
      ) : (
        <div className="dim">绘制中…</div>
      )}
    </div>
  ),
});
