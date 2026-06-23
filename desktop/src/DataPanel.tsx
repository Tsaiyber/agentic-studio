import { useCallback, useEffect, useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";

import { PlotView } from "./PlotView";

const ENGINE = "http://127.0.0.1:8765";

interface Entry {
  name: string;
  dir: boolean;
  size: number | null;
}
type FilesResp =
  | { type: "dir"; path: string; entries: Entry[] }
  | { type: "text"; suffix: string; text: string }
  | { type: "binary"; suffix: string; size: number }
  | { type: "missing" };

type Kind = "md" | "csv" | "image" | "json" | "text";
interface Preview {
  name: string;
  kind: Kind;
  body: string;
}

const kindOf = (name: string): Kind => {
  const n = name.toLowerCase();
  if (n.endsWith(".md") || n.endsWith(".markdown")) return "md";
  if (n.endsWith(".csv")) return "csv";
  if (/\.(png|jpe?g|gif|webp)$/.test(n)) return "image";
  if (n.endsWith(".json")) return "json";
  return "text";
};

// .json：若是 Plotly 图规格（含 data 数组）→ 渲染图；否则美化 JSON。
function JsonView({ text }: { text: string }) {
  try {
    const obj = JSON.parse(text);
    if (obj && Array.isArray(obj.data)) return <PlotView figure={obj} />;
    return <pre>{JSON.stringify(obj, null, 2)}</pre>;
  } catch {
    return <pre>{text}</pre>;
  }
}

function CsvTable({ csv }: { csv: string }) {
  const rows = csv
    .trim()
    .split(/\r?\n/)
    .map((l) => l.split(","));
  if (!rows.length) return null;
  const [head, ...body] = rows;
  return (
    <table className="dt">
      <thead>
        <tr>{head.map((h, i) => <th key={i}>{h}</th>)}</tr>
      </thead>
      <tbody>
        {body.map((r, i) => (
          <tr key={i}>{r.map((c, j) => <td key={j}>{c}</td>)}</tr>
        ))}
      </tbody>
    </table>
  );
}

export function DataPanel({ sessionId }: { sessionId: string }) {
  const [cwd, setCwd] = useState("");
  const [entries, setEntries] = useState<Entry[]>([]);
  const [missing, setMissing] = useState(false);
  const [preview, setPreview] = useState<Preview | null>(null);

  const loadDir = useCallback(
    (path: string) => {
      fetch(`${ENGINE}/sessions/${sessionId}/files?path=${encodeURIComponent(path)}`)
        .then((r) => r.json())
        .then((d: FilesResp) => {
          if (d.type === "dir") {
            setCwd(d.path);
            setEntries(d.entries);
            setMissing(false);
          } else if (d.type === "missing") {
            setMissing(true);
            setEntries([]);
          }
        })
        .catch(() => setMissing(true));
    },
    [sessionId],
  );

  useEffect(() => {
    setPreview(null);
    loadDir("");
  }, [loadDir]);

  const open = (e: Entry) => {
    const full = cwd ? `${cwd}/${e.name}` : e.name;
    if (e.dir) {
      loadDir(full);
      return;
    }
    const kind = kindOf(e.name);
    if (kind === "image") {
      setPreview({
        name: e.name,
        kind,
        body: `${ENGINE}/sessions/${sessionId}/raw?path=${encodeURIComponent(full)}`,
      });
      return;
    }
    fetch(`${ENGINE}/sessions/${sessionId}/files?path=${encodeURIComponent(full)}`)
      .then((r) => r.json())
      .then((d: FilesResp) => {
        if (d.type === "text") setPreview({ name: e.name, kind, body: d.text });
      });
  };

  const up = () => {
    if (!cwd) return;
    const p = cwd.split("/");
    p.pop();
    loadDir(p.join("/"));
  };

  return (
    <aside className="panel right">
      <div className="sec-h" style={{ marginTop: 0 }}>
        数据 · 产物
        <button className="mini" onClick={() => loadDir(cwd)} title="刷新">
          ⟳
        </button>
      </div>
      <div className="crumbs">
        /{cwd}
        {cwd && (
          <button className="mini" onClick={up}>
            ↑上级
          </button>
        )}
      </div>

      {missing && <div className="dim">（该会话还没产物——发条消息让它写点东西）</div>}

      <ul className="tree">
        {entries.map((e) => (
          <li key={e.name} className={e.dir ? "dir" : "file"} onClick={() => open(e)}>
            {e.dir ? "📁" : "📄"} {e.name}
          </li>
        ))}
      </ul>

      {preview && (
        <div className="preview">
          <div className="sec-h">
            {preview.name}
            <button className="mini" onClick={() => setPreview(null)}>
              ✕
            </button>
          </div>
          {preview.kind === "image" && (
            <img className="img-view" src={preview.body} alt={preview.name} />
          )}
          {preview.kind === "md" && (
            <div className="md">
              <Markdown remarkPlugins={[remarkGfm]}>{preview.body}</Markdown>
            </div>
          )}
          {preview.kind === "csv" && <CsvTable csv={preview.body} />}
          {preview.kind === "json" && <JsonView text={preview.body} />}
          {preview.kind === "text" && <pre>{preview.body}</pre>}
        </div>
      )}
    </aside>
  );
}
