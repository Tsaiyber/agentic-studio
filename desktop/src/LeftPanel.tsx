import { useCallback, useEffect, useState } from "react";

const ENGINE = "http://127.0.0.1:8765";

interface Unit {
  name: string;
  kind: string;
  description: string;
}

interface ResState {
  mounts: { prefix: string; target: string }[];
  db: { alias: string; dsn: string }[];
  corpus: string | null;
}

const KINDS: { kind: string; title: string }[] = [
  { kind: "capability", title: "能力" },
  { kind: "workflow", title: "工作流" },
  { kind: "plugin", title: "领域 plugin" },
];

// 组织 workspace：挂载/卸载资源（文件夹/文件、URL、git、postgres DSN），热加载、对话不断。
function Resources({ sessionId }: { sessionId: string }) {
  const [res, setRes] = useState<ResState | null>(null);
  const [src, setSrc] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const refresh = useCallback(() => {
    fetch(`${ENGINE}/sessions/${sessionId}/resources`)
      .then((r) => r.json())
      .then(setRes)
      .catch(() => {});
  }, [sessionId]);
  useEffect(refresh, [refresh]);

  const add = () => {
    if (!src.trim()) return;
    setBusy(true);
    setErr(null);
    fetch(`${ENGINE}/sessions/${sessionId}/resources`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ source: src.trim(), name: name.trim() || null }),
    })
      .then(async (r) => {
        if (!r.ok) throw new Error((await r.json()).detail || `HTTP ${r.status}`);
        return r.json();
      })
      .then((d: ResState) => {
        setRes(d);
        setSrc("");
        setName("");
      })
      .catch((e) => setErr(String(e.message || e)))
      .finally(() => setBusy(false));
  };

  const remove = (prefix: string) => {
    setBusy(true);
    fetch(`${ENGINE}/sessions/${sessionId}/resources?prefix=${encodeURIComponent(prefix)}`, {
      method: "DELETE",
    })
      .then((r) => r.json())
      .then(setRes)
      .catch(() => {})
      .finally(() => setBusy(false));
  };

  const empty = res && !res.mounts.length && !res.db.length;
  return (
    <div className="sec">
      <div className="sec-h">
        资源 · workspace
        <button className="mini" onClick={refresh} title="刷新">
          ⟳
        </button>
      </div>
      <div className="res-add">
        <input
          placeholder="文件夹/文件 · URL · git · postgres DSN"
          value={src}
          onChange={(e) => setSrc(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && add()}
        />
        <div className="res-row">
          <input
            className="res-name"
            placeholder="名称(可选)"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
          <button className="mini" disabled={busy} onClick={add}>
            {busy ? "…" : "挂载"}
          </button>
        </div>
      </div>
      {err && <div className="status err">{err}</div>}
      {res?.mounts.map((m) => (
        <div className="unit" key={m.prefix}>
          <div className="unit-name">
            {m.prefix}
            <button className="mini" onClick={() => remove(m.prefix)}>
              ✕
            </button>
          </div>
          <div className="unit-desc">{m.target}</div>
        </div>
      ))}
      {res?.db.map((d) => (
        <div className="unit" key={d.alias}>
          <div className="unit-name">
            /db/{d.alias}
            <button className="mini" onClick={() => remove(`/db/${d.alias}`)}>
              ✕
            </button>
          </div>
          <div className="unit-desc">{d.dsn}</div>
        </div>
      ))}
      {empty && <div className="dim">（未挂资源——挂个文件夹/DB 试试）</div>}
    </div>
  );
}

export function LeftPanel({ sessionId }: { sessionId: string }) {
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

      <Resources sessionId={sessionId} />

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
    </aside>
  );
}
