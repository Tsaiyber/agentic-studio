import { useCallback, useEffect, useState } from "react";

const ENGINE = "http://127.0.0.1:8765";

type MountKind = "folder" | "file" | "remote";
interface Mount {
  prefix: string;
  target: string;
  kind: MountKind;
}
interface ResState {
  mounts: Mount[];
  db: { alias: string; dsn: string }[];
  corpus: string | null;
}

// 分类元信息（标签 + 角标），角标沿用 DataPanel 的 [..] 风格、不引氛围色（调性：彩色只给边框）。
const KIND: Record<MountKind, { label: string; tag: string }> = {
  folder: { label: "文件夹", tag: "[dir]" },
  file: { label: "文件", tag: "[file]" },
  remote: { label: "链接 / 远程", tag: "[link]" },
};

// 组织 workspace：分类管理文件夹/文件/链接·git/数据库/语料，热加载、对话不断。
export function Resources({ sessionId }: { sessionId: string }) {
  const [res, setRes] = useState<ResState | null>(null);
  const [src, setSrc] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const refresh = useCallback(() => {
    fetch(`${ENGINE}/sessions/${sessionId}/resources`)
      .then((r) => r.json())
      .then(setRes)
      .catch(() => setErr("读取资源失败（确认引擎在跑）"));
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
      .catch(() => setErr("卸载失败"))
      .finally(() => setBusy(false));
  };

  const group = (k: MountKind) => (res?.mounts ?? []).filter((m) => m.kind === k);
  const total =
    (res?.mounts.length ?? 0) + (res?.db.length ?? 0) + (res?.corpus ? 1 : 0);

  const Item = ({ prefix, target }: { prefix: string; target: string }) => (
    <div className="unit" key={prefix}>
      <div className="unit-name">
        <span className="unit-prefix">{prefix}</span>
        <button className="mini" title="卸载" onClick={() => remove(prefix)}>
          ✕
        </button>
      </div>
      <div className="unit-desc" title={target}>{target}</div>
    </div>
  );

  const Section = ({ kind }: { kind: MountKind }) => {
    const items = group(kind);
    if (!items.length) return null;
    return (
      <div className="res-group">
        <div className="res-group-h">
          <span className="res-tag">{KIND[kind].tag}</span> {KIND[kind].label}
          <span className="res-count">{items.length}</span>
        </div>
        {items.map((m) => (
          <Item key={m.prefix} prefix={m.prefix} target={m.target} />
        ))}
      </div>
    );
  };

  return (
    <div className="res">
      <div className="sec-h" style={{ marginTop: 0 }}>组织 workspace · 资源</div>
      <div className="res-add">
        <input
          placeholder="文件夹 / 文件 · http(s) 链接 · git · postgres DSN"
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
        <div className="res-hint dim">粘贴本地路径 / 链接 / git / DSN，自动识别并归类</div>
      </div>

      {err && <div className="status err">{err}</div>}

      {!res && <div className="dim">加载中…</div>}

      {res && (
        <>
          <Section kind="folder" />
          <Section kind="file" />
          <Section kind="remote" />
          {res.db.length > 0 && (
            <div className="res-group">
              <div className="res-group-h">
                <span className="res-tag">[db]</span> 数据库
                <span className="res-count">{res.db.length}</span>
              </div>
              {res.db.map((d) => (
                <div className="unit" key={d.alias}>
                  <div className="unit-name">
                    <span className="unit-prefix">/db/{d.alias}</span>
                    <button className="mini" title="卸载" onClick={() => remove(`/db/${d.alias}`)}>
                      ✕
                    </button>
                  </div>
                  <div className="unit-desc" title={d.dsn}>{d.dsn}</div>
                </div>
              ))}
            </div>
          )}
          {res.corpus && (
            <div className="res-group">
              <div className="res-group-h">
                <span className="res-tag">[corpus]</span> 语料（只读）
              </div>
              <div className="unit">
                <div className="unit-desc" title={res.corpus}>{res.corpus}</div>
              </div>
            </div>
          )}
          {total === 0 && <div className="dim">（未挂资源——挂个文件夹 / DB 试试）</div>}
        </>
      )}
    </div>
  );
}
