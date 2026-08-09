/// <reference types="vite/client" />

// 引擎地址的唯一来源。默认本机 8765；该端口被别的进程占用（或要连另一个引擎）时，
// 起 vite 前设 VITE_ENGINE_URL 覆盖，例如 VITE_ENGINE_URL=http://127.0.0.1:8766。
export const ENGINE: string =
  import.meta.env.VITE_ENGINE_URL ?? "http://127.0.0.1:8765";
