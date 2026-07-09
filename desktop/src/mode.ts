import { createContext, useContext } from "react";

// 明/暗两套模式（Astryx <Theme mode>）。持久化到 localStorage，默认暗色。
export type Mode = "light" | "dark";
export const MODE_KEY = "as.mode";

export const readMode = (): Mode => (localStorage.getItem(MODE_KEY) === "light" ? "light" : "dark");

export const ModeCtx = createContext<{ mode: Mode; setMode: (m: Mode) => void }>({
  mode: "dark",
  setMode: () => {},
});

export const useMode = () => useContext(ModeCtx);
