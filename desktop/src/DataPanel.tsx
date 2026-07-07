import { EmptyState } from "@astryxdesign/core/EmptyState";
import { Icon } from "@astryxdesign/core/Icon";
import { IconButton } from "@astryxdesign/core/IconButton";
import { Kbd } from "@astryxdesign/core/Kbd";
import { HStack } from "@astryxdesign/core/Layout";
import { List, ListItem } from "@astryxdesign/core/List";
import { Text } from "@astryxdesign/core/Text";
import { TextInput } from "@astryxdesign/core/TextInput";
import { lazy, type ReactNode, Suspense, useCallback, useEffect, useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";

import { ChartFromFile } from "./ChartFromFile";
import * as Ic from "./icons";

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

// 简单地址规整：无 scheme 补 https://
const normUrl = (s: string): string => {
  const t = s.trim();
  if (!t) return "";
  if (/^(https?:|data:|about:)/i.test(t)) return t;
  return `https://${t}`;
};

type Tool = null | "files" | "browser" | "terminal";

export function DataPanel({ sessionId }: { sessionId: string }) {
  const [tool, setTool] = useState<Tool>(null); // null = 启动器（参考 Codex 右栏）
  const [cwd, setCwd] = useState("");
  const [entries, setEntries] = useState<Entry[]>([]);
  const [missing, setMissing] = useState(false);
  const [opened, setOpened] = useState<Opened | null>(null);
  const [addr, setAddr] = useState("");
  const [url, setUrl] = useState("");
  const [full, setFull] = useState(false); // 放大全屏 canvas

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

  // 切会话：回启动器、清查看器、重载根目录
  useEffect(() => {
    setOpened(null);
    setFull(false);
    setCwd("");
    loadDir("");
  }, [loadDir]);

  // Esc：先退全屏 canvas，再关查看器
  useEffect(() => {
    if (!opened && !full) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      if (full) setFull(false);
      else setOpened(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [opened, full]);

  const openEntry = (e: Entry) => {
    const path = cwd ? `${cwd}/${e.name}` : e.name;
    if (e.dir) {
      loadDir(path);
      return;
    }
    const kind = kindOf(e.name);
    if (kind === "image") {
      setOpened({
        name: e.name,
        kind,
        body: `${ENGINE}/sessions/${sessionId}/raw?path=${encodeURIComponent(path)}`,
      });
      return;
    }
    fetch(`${ENGINE}/sessions/${sessionId}/files?path=${encodeURIComponent(path)}`)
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

  const go = () => setUrl(normUrl(addr));

  // 启动器：文件 / 浏览器 / 终端（Codex 右栏空态）
  const launcher = (
    <List density="spacious">
      <ListItem
        label="文件"
        description="会话产物 / workspace 文件"
        startContent={<Icon icon={Ic.Files} />}
        endContent={<Kbd keys="mod+p" />}
        onClick={() => setTool("files")}
      />
      <ListItem
        label="浏览器"
        description="内嵌网页 / 查看 agent 抓取的页面"
        startContent={<Icon icon={Ic.Globe} />}
        endContent={<Kbd keys="mod+t" />}
        onClick={() => setTool("browser")}
      />
      <ListItem
        label="终端"
        description="（未接入 — 需后端 exec/PTY）"
        startContent={<Icon icon={Ic.Terminal} />}
        onClick={() => setTool("terminal")}
      />
    </List>
  );

  const filesList = (
    <>
      {cwd && <div className="crumbs">/{cwd}</div>}
      {missing ? (
        <EmptyState title="还没有产物" description="发条消息让 agent 写点东西。" />
      ) : (
        <List density="compact">
          {cwd && (
            <ListItem label=".. 上级" startContent={<Icon icon="chevronLeft" />} onClick={up} />
          )}
          {entries.map((e) => (
            <ListItem
              key={e.name}
              label={e.name}
              description={!e.dir && e.size != null ? `${(e.size / 1024).toFixed(0)} KB` : undefined}
              startContent={<Text type="code" size="2xs" color="secondary">{iconOf(e)}</Text>}
              onClick={() => openEntry(e)}
            />
          ))}
        </List>
      )}
    </>
  );

  const browserBody = (fullscreen: boolean) => (
    <div className="browser">
      <div className="browser-bar">
        <TextInput
          label="网址"
          isLabelHidden
          value={addr}
          onChange={(v) => setAddr(v)}
          onKeyDown={(e) => e.key === "Enter" && go()}
          placeholder="输入网址…（agent 抓取的页面也可在此查看）"
          startIcon={<Icon icon="search" />}
        />
        <IconButton label="前往" icon={<Icon icon="chevronRight" />} size="sm" onClick={go} />
        <IconButton
          label={fullscreen ? "退出全屏" : "放大全屏"}
          icon={<Ic.Plus />}
          size="sm"
          variant="ghost"
          onClick={() => setFull(!fullscreen)}
        />
      </div>
      {url ? (
        <iframe
          className="browser-frame"
          src={url}
          title="browser"
          sandbox="allow-scripts allow-same-origin allow-forms allow-popups"
        />
      ) : (
        <div className="dim browser-empty">输入网址浏览（部分站点禁止内嵌）</div>
      )}
    </div>
  );

  const fileViewer = (fullscreen: boolean) =>
    opened && (
      <div className={fullscreen ? "canvas-view" : "file-inline"}>
        <div className="viewer-head">
          <Text type="label" maxLines={1}>{opened.name}</Text>
          <IconButton
            label={fullscreen ? "退出全屏" : "放大全屏"}
            icon={<Ic.Plus />}
            size="sm"
            variant="ghost"
            onClick={() => setFull(!fullscreen)}
          />
        </div>
        <div className="viewer-body">
          <Viewer {...opened} sessionId={sessionId} />
        </div>
      </div>
    );

  const toolTitle = tool === "files" ? "文件" : tool === "browser" ? "浏览器" : "终端";
  // 头部返回：查看文件时先回文件列表，否则回启动器
  const back = () => {
    if (tool === "files" && opened) setOpened(null);
    else setTool(null);
  };

  return (
    <div className="rp-root">
      {tool === null ? (
        launcher
      ) : (
        <>
          <HStack gap={1} padding={2}>
            <IconButton
              label="返回"
              icon={<Icon icon="chevronLeft" />}
              size="sm"
              variant="ghost"
              onClick={back}
            />
            <Text type="label">{toolTitle}</Text>
            {tool === "files" && !opened && (
              <IconButton
                label="刷新"
                icon={<Icon icon="arrowsUpDown" />}
                size="sm"
                variant="ghost"
                onClick={() => loadDir(cwd)}
              />
            )}
          </HStack>

          {tool === "files" && (opened ? fileViewer(false) : filesList)}
          {tool === "browser" && browserBody(false)}
          {tool === "terminal" && (
            <EmptyState title="终端未接入" description="需要后端 exec / PTY，稍后接。" />
          )}
        </>
      )}

      {full && (
        <div className="canvas-overlay">
          {tool === "browser" ? browserBody(true) : fileViewer(true)}
        </div>
      )}
    </div>
  );
}
