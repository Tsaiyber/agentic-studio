import { lazy, type ReactNode, Suspense, useCallback, useEffect, useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";

import { ChartFromFile } from "./ChartFromFile";
import { JudgmentQueue } from "./JudgmentQueue";
import { SessionStats } from "./SessionStats";

// #5 懒加载 plotly（用到图才下载，缩小初始包）
const PlotView = lazy(() => import("./PlotView").then((m) => ({ default: m.PlotView })));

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
interface Opened {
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
const iconOf = (e: Entry): string => {
  if (e.dir) return "[dir]";
  const k = kindOf(e.name);
  return k === "image" ? "[img]" : k === "md" ? "[md]" : k === "csv" ? "[csv]" : k === "json" ? "[json]" : "[txt]";
};

// .json：若是 Plotly 图规格（含 data 数组）→ 渲染图；否则美化 JSON。
function JsonView({ text, name = "chart" }: { text: string; name?: string }) {
  try {
    const obj = JSON.parse(text);
    if (obj && Array.isArray(obj.data))
      return (
        <Suspense fallback={<div className="dim">图表加载中…</div>}>
          <PlotView figure={obj} filename={name.replace(/\.plotly\.json$|\.json$/i, "")} />
        </Suspense>
      );
    return <pre>{JSON.stringify(obj, null, 2)}</pre>;
  } catch {
    return <pre>{text}</pre>;
  }
}

function CsvTable({ csv }: { csv: string }) {
  const rows = csv.trim().split(/\r?\n/).map((l) => l.split(","));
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

// markdown 里的图片：.plotly.json → 交互图（render_chart 产物）；其它 → 工作区 raw 端点
//（相对路径按本会话解析）。报告用 ![标题](figures/chart-N.plotly.json) 即可内联出交互图。
function MdImg({ sessionId, src, alt }: { sessionId: string; src?: string; alt?: string }) {
  if (!src) return null;
  if (/\.plotly\.json$/i.test(src)) return <ChartFromFile sessionId={sessionId} path={src} />;
  const url = /^(https?:|data:)/i.test(src)
    ? src
    : `${ENGINE}/sessions/${sessionId}/raw?path=${encodeURIComponent(src)}`;
  return <img className="img-view" src={url} alt={alt ?? ""} />;
}

// 递归取 React children 的纯文本（用于识别 PCN 核验徽章）。
function childText(node: unknown): string {
  if (typeof node === "string") return node;
  if (Array.isArray(node)) return node.map(childText).join("");
  if (node && typeof node === "object" && "props" in node) {
    return childText((node as { props: { children?: unknown } }).props.children);
  }
  return "";
}

// PCN 数字核验徽章（render_chart/grounded-write 产出的 blockquote）→ 样式化 callout：
// 全核验=绿边、有未通过=红边。渲染层识别，不改源文、不做逐数脆匹配。
function MdBlockquote({ children }: { children?: unknown }) {
  const txt = childText(children);
  if (txt.includes("数字核验")) {
    const cls = txt.includes("未通过") ? "pcn-callout warn" : "pcn-callout ok";
    return <div className={cls}>{children as ReactNode}</div>;
  }
  return <blockquote>{children as ReactNode}</blockquote>;
}

// 点卡放大 → 全窗 overlay 里的类型化查看器
function Viewer({ kind, body, name, sessionId }: Opened & { sessionId: string }) {
  if (kind === "image") return <img className="img-view" src={body} alt={name} />;
  if (kind === "md")
    return (
      <div className="md">
        <Markdown
          remarkPlugins={[remarkGfm]}
          components={{
            img: ({ src, alt }) => (
              <MdImg sessionId={sessionId} src={typeof src === "string" ? src : undefined} alt={alt} />
            ),
            blockquote: ({ children }) => <MdBlockquote>{children}</MdBlockquote>,
          }}
        >
          {body}
        </Markdown>
      </div>
    );
  if (kind === "csv") return <CsvTable csv={body} />;
  if (kind === "json") return <JsonView text={body} name={name} />;
  return <pre>{body}</pre>;
}

export function DataPanel({ sessionId }: { sessionId: string }) {
  const [cwd, setCwd] = useState("");
  const [entries, setEntries] = useState<Entry[]>([]);
  const [missing, setMissing] = useState(false);
  const [opened, setOpened] = useState<Opened | null>(null); // 点卡放大 → 全窗 overlay
  const [reloadKey, setReloadKey] = useState(0); // ⟳ 刷新会话观测概览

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
    setOpened(null);
    loadDir("");
  }, [loadDir]);

  // Esc 关 overlay
  useEffect(() => {
    if (!opened) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpened(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [opened]);

  const openEntry = (e: Entry) => {
    const full = cwd ? `${cwd}/${e.name}` : e.name;
    if (e.dir) {
      loadDir(full);
      return;
    }
    const kind = kindOf(e.name);
    if (kind === "image") {
      setOpened({
        name: e.name,
        kind,
        body: `${ENGINE}/sessions/${sessionId}/raw?path=${encodeURIComponent(full)}`,
      });
      return;
    }
    fetch(`${ENGINE}/sessions/${sessionId}/files?path=${encodeURIComponent(full)}`)
      .then((r) => r.json())
      .then((d: FilesResp) => {
        if (d.type === "text") setOpened({ name: e.name, kind, body: d.text });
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
      <SessionStats sessionId={sessionId} reloadKey={reloadKey} />
      <JudgmentQueue sessionId={sessionId} />
      <div className="sec-h" style={{ marginTop: 0 }}>
        数据 · 产物
        <button
          className="mini"
          onClick={() => {
            loadDir(cwd);
            setReloadKey((k) => k + 1);
          }}
          title="刷新"
        >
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

      <div className="card-grid">
        {entries.map((e) => (
          <button
            key={e.name}
            className={`card ${e.dir ? "dir" : ""}`}
            onClick={() => openEntry(e)}
            title={e.name}
          >
            <span className="card-icon">{iconOf(e)}</span>
            <span className="card-name">{e.name}</span>
            {!e.dir && e.size != null && (
              <span className="card-meta">{(e.size / 1024).toFixed(0)}KB</span>
            )}
          </button>
        ))}
      </div>

      {opened && (
        <div className="viewer-overlay">
          <div className="viewer-overlay-head">
            <span className="vo-title">{opened.name}</span>
            <button className="mini" onClick={() => setOpened(null)} title="关闭 (Esc)">
              ✕
            </button>
          </div>
          <div className="viewer-overlay-body">
            <Viewer {...opened} sessionId={sessionId} />
          </div>
        </div>
      )}
    </aside>
  );
}
