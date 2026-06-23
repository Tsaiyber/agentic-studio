import { useEffect, useState } from "react";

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

export function LeftPanel() {
  const [version, setVersion] = useState<string | null>(null);
  const [err, setErr] = useState(false);
  const [units, setUnits] = useState<Unit[]>([]);

  useEffect(() => {
    fetch(`${ENGINE}/health`)
      .then((r) => r.json())
      .then((d) => setVersion(d.version))
      .catch(() => setErr(true));
    fetch(`${ENGINE}/skills`)
      .then((r) => r.json())
      .then((d) => setUnits(d.units ?? []))
      .catch(() => setErr(true));
  }, []);

  return (
    <aside className="panel left">
      <div className="brand">Agentic Studio</div>
      <div className={`status ${err ? "err" : version ? "ok" : ""}`}>
        引擎：{err ? "未连接" : version ? `已连接 v${version}` : "检测中…"}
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

      <div className="hint">资源热加载（DB / 文件夹 / shapefile）面板 · 下一步</div>
    </aside>
  );
}
