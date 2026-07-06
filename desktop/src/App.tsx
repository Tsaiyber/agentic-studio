import { useEffect, useMemo, useRef, useState } from "react";

import { ChatPane } from "./ChatPane";
import { type Cmd, CommandPalette } from "./CommandPalette";
import { DataPanel } from "./DataPanel";
import { SessionList } from "./SessionList";
import { SettingsDrawer } from "./SettingsDrawer";
import { SkillsDrawer } from "./SkillsDrawer";
import { StatusBar, type Usage } from "./StatusBar";
import { applyTheme, getTheme, toggleTheme } from "./theme";

const ENGINE = "http://127.0.0.1:8765";

export default function App() {
  const [active, setActive] = useState("");
  const [title, setTitle] = useState("");
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [skillsOpen, setSkillsOpen] = useState(false);
  const [leftOpen, setLeftOpen] = useState(true);
  const [rightOpen, setRightOpen] = useState(true);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [running, setRunning] = useState(false); // #1 当前会话 agent 是否在跑
  const runningRef = useRef(false);
  const setRun = (b: boolean) => {
    runningRef.current = b;
    setRunning(b);
  };
  // 用量/成本状态栏（后端 usage 事件 → /agui CustomEvent）：上回合用量 + 本会话累计成本。
  const [usage, setUsage] = useState<Usage | null>(null);
  const [sessionCost, setSessionCost] = useState(0);
  const onUsage = (u: Usage) => {
    setUsage(u);
    const c = u.cost;
    if (typeof c === "number") setSessionCost((prev) => prev + c);
  };
  const switchSession = (id: string, t: string) => {
    if (runningRef.current) return; // #1 运行中不切会话
    setActive(id);
    setTitle(t);
  };

  useEffect(() => {
    applyTheme(getTheme());
  }, []);

  // 切会话：重置用量/成本状态栏（累计成本按会话计）。
  useEffect(() => {
    setUsage(null);
    setSessionCost(0);
  }, [active]);

  // ⌘K / Ctrl+K 唤起命令面板
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((v) => !v);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const newSession = () => {
    if (runningRef.current) return; // #1 运行中不起新会话
    const id = crypto.randomUUID().slice(0, 8);
    fetch(`${ENGINE}/sessions`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: id, title: "新会话" }),
    }).finally(() => {
      setActive(id);
      setTitle("新会话");
    });
  };

  const commands = useMemo<Cmd[]>(
    () => [
      { id: "new", label: "＋ 新建会话", run: newSession },
      { id: "theme", label: "切换 明/暗 主题", run: () => applyTheme(toggleTheme()) },
      { id: "left", label: "开/关 会话栏", run: () => setLeftOpen((v) => !v) },
      { id: "right", label: "开/关 数据面板", run: () => setRightOpen((v) => !v) },
      { id: "skills", label: "打开技能面板", run: () => setSkillsOpen(true) },
      { id: "settings", label: "打开设置", run: () => setSettingsOpen(true) },
    ],
    [],
  );

  // bootstrap：选第一个会话；没有就建一个主会话。
  useEffect(() => {
    fetch(`${ENGINE}/sessions`)
      .then((r) => r.json())
      .then((d) => {
        const list = d.sessions ?? [];
        if (list.length) {
          setActive(list[0].session_id);
          setTitle(list[0].title || list[0].session_id);
        } else {
          fetch(`${ENGINE}/sessions`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ session_id: "main", title: "主会话" }),
          }).finally(() => {
            setActive("main");
            setTitle("主会话");
          });
        }
      })
      .catch(() => {
        setActive("main");
        setTitle("主会话");
      });
  }, []);

  if (!active) {
    return <div className="boot">连接引擎中…（确认 `uv run agentic-studio serve` 在跑）</div>;
  }

  return (
    <div className="app">
      <header className="topbar">
        <button
          className={`mini ${leftOpen ? "on" : ""}`}
          onClick={() => setLeftOpen((v) => !v)}
          title="会话栏"
        >
          ☰
        </button>
        <span className="brand">Agentic Studio</span>
        <span className="cur">{title}</span>
        {running && <span className="run-dot" title="agent 运行中，暂不可切换会话">● 运行中…</span>}
        <button
          className={`mini ${rightOpen ? "on" : ""}`}
          onClick={() => setRightOpen((v) => !v)}
          title="数据面板"
        >
          ▦
        </button>
        <button className="mini" onClick={() => setSkillsOpen(true)} title="技能面板">
          ⚡
        </button>
        <button className="mini" onClick={() => setPaletteOpen(true)} title="命令面板 (⌘K)">
          ⌘K
        </button>
        <button className="mini gear" onClick={() => setSettingsOpen(true)} title="设置">
          ⚙️
        </button>
      </header>

      <div
        className="cols"
        style={{
          gridTemplateColumns: [leftOpen ? "220px" : null, "1fr", rightOpen ? "320px" : null]
            .filter(Boolean)
            .join(" "),
        }}
      >
        {leftOpen && (
          <SessionList active={active} onSelect={switchSession} disabled={running} />
        )}
        <ChatPane sessionId={active} onRunningChange={setRun} onUsage={onUsage} />
        {rightOpen && <DataPanel sessionId={active} />}
      </div>

      <StatusBar
        running={running}
        usage={usage}
        sessionCost={sessionCost}
        onModelClick={() => setSettingsOpen(true)}
      />

      <SettingsDrawer
        open={settingsOpen}
        onClose={() => setSettingsOpen(false)}
        sessionId={active}
      />

      <SkillsDrawer open={skillsOpen} onClose={() => setSkillsOpen(false)} sessionId={active} />

      <CommandPalette
        open={paletteOpen}
        onClose={() => setPaletteOpen(false)}
        actions={commands}
        onSelectSession={switchSession}
      />
    </div>
  );
}
