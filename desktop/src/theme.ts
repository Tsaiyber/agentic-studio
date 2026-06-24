// dark/light 主题：写 <html data-theme> 驱动我们自己的 CSS 变量；同时切 .dark 类
// 让 CopilotKit v2（用 .dark 钩子）跟随；持久化到 localStorage。
export type Theme = "dark" | "light";

const KEY = "as-theme";

export function getTheme(): Theme {
  const saved = localStorage.getItem(KEY);
  return saved === "light" ? "light" : "dark";
}

export function applyTheme(t: Theme): void {
  const root = document.documentElement;
  root.setAttribute("data-theme", t);
  root.classList.toggle("dark", t === "dark"); // CopilotKit v2 暗色钩子
  localStorage.setItem(KEY, t);
}

export function toggleTheme(): Theme {
  const next: Theme = getTheme() === "dark" ? "light" : "dark";
  applyTheme(next);
  return next;
}
