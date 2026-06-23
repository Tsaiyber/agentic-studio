import { useEffect, useState } from "react";

import { getTheme, type Theme, toggleTheme } from "./theme";

const ENGINE = "http://127.0.0.1:8765";

interface Unit {
  name: string;
  kind: string;
  description: string;
}

const KINDS: { kind: string; title: string }[] = [
  { kind: "capability", title: "能力" },
  { kind: "workflow", title: "工作流" },
  { kind: "plugin", title: "领域 plugin" },
];

export function SettingsDrawer({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [theme, setTheme] = useState<Theme>(getTheme());
  const [units, setUnits] = useState<Unit[]>([]);

  useEffect(() => {
    if (open) {
      fetch(`${ENGINE}/skills`)
        .then((r) => r.json())
        .then((d) => setUnits(d.units ?? []))
        .catch(() => {});
    }
  }, [open]);

  if (!open) return null;
  return (
    <>
      <div className="drawer-scrim" onClick={onClose} />
      <div className="drawer">
        <div className="sec-h" style={{ marginTop: 0 }}>
          设置
          <button className="mini" onClick={onClose}>
            ✕
          </button>
        </div>

        <div className="sec">
          <div className="sec-h">主题</div>
          <button className="btn" onClick={() => setTheme(toggleTheme())}>
            {theme === "dark" ? "🌙 暗色" : "☀️ 亮色"} · 点击切换
          </button>
        </div>

        <div className="sec">
          <div className="sec-h">模型</div>
          <div className="dim">切换：Phase B</div>
        </div>

        {KINDS.map(({ kind, title }) => {
          const items = units.filter((u) => u.kind === kind);
          if (!items.length) return null;
          return (
            <div className="sec" key={kind}>
              <div className="sec-h">
                {title}
                <span className="count">{items.length}</span>
              </div>
              {items.map((u) => (
                <div className="unit" key={u.name} title={u.description}>
                  <div className="unit-name">{u.name}</div>
                  <div className="unit-desc">{u.description}</div>
                </div>
              ))}
            </div>
          );
        })}

        <div className="sec">
          <div className="sec-h">MCP 管理</div>
          <div className="dim">增删 MCP 服务器：Phase B</div>
        </div>
      </div>
    </>
  );
}
