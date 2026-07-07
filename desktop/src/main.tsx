import { Theme } from "@astryxdesign/core";
import { neutralTheme } from "@astryxdesign/theme-neutral/built";
import React from "react";
import ReactDOM from "react-dom/client";

// Astryx 设计系统（Meta 开源 · agent-ready）：预编译 CSS + 中性主题，暗色。
// 顺序：reset → 组件 → 主题 CSS。业务样式(styles.css)由 index.html 先加载，这里注入的在其后 → Astryx 定全局面板/字体。
import "@astryxdesign/core/reset.css";
import "@astryxdesign/core/astryx.css";
import "@astryxdesign/theme-neutral/theme.css";

import App from "./App";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <Theme theme={neutralTheme} mode="dark">
      <App />
    </Theme>
  </React.StrictMode>,
);
