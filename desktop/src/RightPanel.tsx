import { useCallback, useEffect, useState } from "react";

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

interface Preview {
  name: string;
  kind: "text" | "image";
  body: string;
}

const isImage = (n: string) => /\.(png|jpe?g|gif|webp)$/i.test(n);

export function RightPanel({ sessionId }: { sessionId: string }) {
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
    loadDir("");
  }, [loadDir]);

  const open = (e: Entry) => {
    const full = cwd ? `${cwd}/${e.name}` : e.name;
    if (e.dir) {
      loadDir(full);
      return;
    }
    if (isImage(e.name)) {
      setPreview({
        name: e.name,
        kind: "image",
        body: `${ENGINE}/sessions/${sessionId}/raw?path=${encodeURIComponent(full)}`,
      });
      return;
    }
    fetch(`${ENGINE}/sessions/${sessionId}/files?path=${encodeURIComponent(full)}`)
      .then((r) => r.json())
      .then((d: FilesResp) => {
        if (d.type === "text") setPreview({ name: e.name, kind: "text", body: d.text });
      });
  };

  const up = () => {
    if (!cwd) return;
    const parts = cwd.split("/");
    parts.pop();
    loadDir(parts.join("/"));
  };

  return (
    <aside className="panel right">
      <div className="sec-h" style={{ marginTop: 0 }}>
        工作区产物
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
          {preview.kind === "image" ? (
            <img src={preview.body} alt={preview.name} />
          ) : (
            <pre>{preview.body}</pre>
          )}
        </div>
      )}
    </aside>
  );
}
