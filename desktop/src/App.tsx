import { useEffect, useState } from "react";

import { ChatPane } from "./ChatPane";
import { DataPanel } from "./DataPanel";
import { SessionList } from "./SessionList";
import { SettingsDrawer } from "./SettingsDrawer";
import { applyTheme, getTheme } from "./theme";

const ENGINE = "http://127.0.0.1:8765";

export default function App() {
  const [active, setActive] = useState("");
  const [title, setTitle] = useState("");
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [leftOpen, setLeftOpen] = useState(true);
  const [rightOpen, setRightOpen] = useState(true);

  useEffect(() => {
    applyTheme(getTheme());
  }, []);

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
        <button
          className={`mini ${rightOpen ? "on" : ""}`}
          onClick={() => setRightOpen((v) => !v)}
          title="数据面板"
        >
          ▦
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
          <SessionList
            active={active}
            onSelect={(id, t) => {
              setActive(id);
              setTitle(t);
            }}
          />
        )}
        <ChatPane key={active} sessionId={active} />
        {rightOpen && <DataPanel key={active} sessionId={active} />}
      </div>

      <SettingsDrawer
        open={settingsOpen}
        onClose={() => setSettingsOpen(false)}
        sessionId={active}
      />
    </div>
  );
}
