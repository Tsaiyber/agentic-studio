import { Theme } from "@astryxdesign/core";
import { neutralTheme } from "@astryxdesign/theme-neutral/built";
import React, { useCallback, useState } from "react";
import ReactDOM from "react-dom/client";

// Astryx 设计系统（Meta 开源 · agent-ready）：预编译 CSS + 中性主题。
// 顺序：reset → 组件 → 主题 → 本应用少量结构性辅助类（全部用 Astryx token，自动跟随明/暗）。
import "@astryxdesign/core/reset.css";
import "@astryxdesign/core/astryx.css";
import "@astryxdesign/theme-neutral/theme.css";
import "./styles.css";

import App from "./App";
import { type Mode, MODE_KEY, ModeCtx, readMode } from "./mode";

function Root() {
  const [mode, setModeState] = useState<Mode>(readMode);
  const setMode = useCallback((m: Mode) => {
    localStorage.setItem(MODE_KEY, m);
    setModeState(m);
  }, []);

  return (
    <ModeCtx.Provider value={{ mode, setMode }}>
      <Theme theme={neutralTheme} mode={mode}>
        <App />
      </Theme>
    </ModeCtx.Provider>
  );
}

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <Root />
  </React.StrictMode>,
);
