import { useCallback, useEffect, useState } from "react";

import { getTheme, type Theme, toggleTheme } from "./theme";

const ENGINE = "http://127.0.0.1:8765";

interface Config {
  capabilities: string[];
  model: string;
  available: string[];
}
interface Mcp {
  name: string;
  command: string;
  args?: string[];
}
interface UnitMeta {
  name: string;
  kind: string; // "UnitKind.workflow" | "UnitKind.capability" | …
  description: string;
}
interface ModelInfo {
  id: string;
  tier: string;
  available: boolean;
}

export function SettingsDrawer({
  open,
  onClose,
  sessionId,
}: {
  open: boolean;
  onClose: () => void;
  sessionId: string;
}) {
  const [theme, setTheme] = useState<Theme>(getTheme());
  const [cfg, setCfg] = useState<Config | null>(null);
  const [model, setModel] = useState("");
  const [mcp, setMcp] = useState<Mcp[]>([]);
  const [units, setUnits] = useState<Record<string, UnitMeta>>({});
  const [models, setModels] = useState<ModelInfo[]>([]);
  const [busy, setBusy] = useState(false);
  const [form, setForm] = useState({ name: "", command: "", args: "" });

  const load = useCallback(() => {
    fetch(`${ENGINE}/sessions/${sessionId}/config`)
      .then((r) => r.json())
      .then((c: Config) => {
        setCfg(c);
        setModel(c.model);
      })
      .catch(() => {});
    fetch(`${ENGINE}/sessions/${sessionId}/mcp`)
      .then((r) => r.json())
      .then((d) => setMcp(d.mcp ?? []))
      .catch(() => {});
    // 单位元数据（kind + 描述）——让能力开关有语境；building-block 原语不在 available 里故不显示
    fetch(`${ENGINE}/skills`)
      .then((r) => r.json())
      .then((d: { units?: UnitMeta[] }) => {
        const m: Record<string, UnitMeta> = {};
        (d.units ?? []).forEach((u) => {
          m[u.name] = u;
        });
        setUnits(m);
      })
      .catch(() => {});
    // 模型目录（快速切换下拉）
    fetch(`${ENGINE}/models`)
      .then((r) => r.json())
      .then((d: { models?: ModelInfo[] }) => setModels(d.models ?? []))
      .catch(() => {});
  }, [sessionId]);
  useEffect(() => {
    if (open) load();
  }, [open, load]);

  const patch = (body: object, after: (c: Config) => void) => {
    setBusy(true);
    fetch(`${ENGINE}/sessions/${sessionId}/config`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    })
      .then((r) => r.json())
      .then(after)
      .catch(() => {})
      .finally(() => setBusy(false));
  };

  const toggleCap = (name: string) => {
    if (!cfg) return;
    const next = cfg.capabilities.includes(name)
      ? cfg.capabilities.filter((c) => c !== name)
      : [...cfg.capabilities, name];
    patch({ capabilities: next }, (c) => setCfg({ ...cfg, capabilities: c.capabilities }));
  };
  const applyModel = () => patch({ model }, (c) => cfg && setCfg({ ...cfg, model: c.model }));
  const pickModel = (id: string) => {
    if (!id) return;
    setModel(id);
    patch({ model: id }, (c) => cfg && setCfg({ ...cfg, model: c.model }));
  };

  const addMcp = () => {
    if (!form.name.trim() || !form.command.trim()) return;
    setBusy(true);
    const args = form.args.trim() ? form.args.trim().split(/\s+/) : undefined;
    fetch(`${ENGINE}/sessions/${sessionId}/mcp`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: form.name.trim(), command: form.command.trim(), args }),
    })
      .then((r) => r.json())
      .then((d) => {
        setMcp(d.mcp ?? []);
        setForm({ name: "", command: "", args: "" });
      })
      .catch(() => {})
      .finally(() => setBusy(false));
  };
  const removeMcp = (name: string) => {
    setBusy(true);
    fetch(`${ENGINE}/sessions/${sessionId}/mcp?name=${encodeURIComponent(name)}`, {
      method: "DELETE",
    })
      .then((r) => r.json())
      .then((d) => setMcp(d.mcp ?? []))
      .catch(() => {})
      .finally(() => setBusy(false));
  };

  if (!open) return null;
  return (
    <>
      <div className="drawer-scrim" onClick={onClose} />
      <div className="drawer">
        <div className="sec-h" style={{ marginTop: 0 }}>
          设置{busy ? " · …" : ""}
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
          {models.length > 0 && (
            <select
              className="cfg-in"
              value={models.some((m) => m.id === model) ? model : ""}
              disabled={busy}
              onChange={(e) => pickModel(e.target.value)}
              style={{ marginBottom: 6 }}
            >
              <option value="">快速切换…</option>
              {models.map((m) => (
                <option key={m.id} value={m.id} disabled={!m.available}>
                  {m.id} · {m.tier}
                  {m.available ? "" : "（无 key）"}
                </option>
              ))}
            </select>
          )}
          <div className="res-row">
            <input
              className="cfg-in"
              value={model}
              onChange={(e) => setModel(e.target.value)}
              placeholder="provider:model（或上方快速切换）"
            />
            <button className="mini" disabled={busy} onClick={applyModel}>
              应用
            </button>
          </div>
        </div>

        <div className="sec">
          <div className="sec-h">能力 / 工作流（开关即重建）</div>
          {cfg?.available.map((name) => {
            const u = units[name];
            const isWf = (u?.kind ?? "").includes("workflow");
            return (
              <label className="cap" key={name}>
                <input
                  type="checkbox"
                  checked={cfg.capabilities.includes(name)}
                  disabled={busy}
                  onChange={() => toggleCap(name)}
                />
                <div className="cap-body">
                  <div className="cap-name">
                    {name}
                    <span className="cap-badge">{isWf ? "workflow" : "能力"}</span>
                  </div>
                  {u?.description && <div className="cap-desc">{u.description}</div>}
                </div>
              </label>
            );
          })}
        </div>

        <div className="sec">
          <div className="sec-h">MCP 服务器（stdio）</div>
          <div className="res-add">
            <input
              className="cfg-in"
              placeholder="名称"
              value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
            />
            <input
              className="cfg-in"
              placeholder="命令 如 npx"
              value={form.command}
              onChange={(e) => setForm({ ...form, command: e.target.value })}
            />
            <div className="res-row">
              <input
                className="cfg-in"
                placeholder="参数(空格分隔) 如 -y server-x"
                value={form.args}
                onChange={(e) => setForm({ ...form, args: e.target.value })}
              />
              <button className="mini" disabled={busy} onClick={addMcp}>
                挂载
              </button>
            </div>
          </div>
          {mcp.map((m) => (
            <div className="unit" key={m.name}>
              <div className="unit-name">
                {m.name}
                <button className="mini" onClick={() => removeMcp(m.name)}>
                  ✕
                </button>
              </div>
              <div className="unit-desc">
                {m.command} {(m.args ?? []).join(" ")}
              </div>
            </div>
          ))}
          {!mcp.length && <div className="dim">（未挂 MCP）</div>}
        </div>
      </div>
    </>
  );
}
