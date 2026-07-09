import { AppShell } from "@astryxdesign/core/AppShell";
import { Layout, LayoutPanel } from "@astryxdesign/core/Layout";
import { useEffect, useMemo, useRef, useState } from "react";

import { ChatPane } from "./ChatPane";
import { type Cmd, CommandPalette } from "./CommandPalette";
import { DataPanel } from "./DataPanel";
import { LeftNav } from "./LeftNav";
import { useMode } from "./mode";
import { SettingsDrawer } from "./SettingsDrawer";
import { SkillsDrawer } from "./SkillsDrawer";

const ENGINE = "http://127.0.0.1:8765";

// 新对话归入项目（前端组织，与 LeftNav 共用 localStorage 键）
const assignToProject = (project: string, id: string) => {
  try {
    const m = JSON.parse(localStorage.getItem("as.projects") || "{}");
    m[project] = [...(m[project] || []), id];
    localStorage.setItem("as.projects", JSON.stringify(m));
  } catch {
    /* ignore */
  }
};

export default function App() {
  const { mode, setMode } = useMode();
  const [active, setActive] = useState("");
  const [, setTitle] = useState(""); // 当前会话标题（暂无 topbar 展示，切换时仍记录）
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [skillsOpen, setSkillsOpen] = useState(false);
  const [leftOpen, setLeftOpen] = useState(true);
  const [rightOpen, setRightOpen] = useState(true);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [running, setRunning] = useState(false); // agent 是否在跑
  const runningRef = useRef(false);
  const setRun = (b: boolean) => {
    runningRef.current = b;
    setRunning(b);
  };

  const switchSession = (id: string, t: string) => {
    if (runningRef.current) return; // 运行中不切会话
    setActive(id);
    setTitle(t);
  };

  // ⌘K / Ctrl+K 唤起命令面板（也是 SideNav「搜索」）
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

  const newSession = (project?: string) => {
    if (runningRef.current) return;
    const id = crypto.randomUUID().slice(0, 8);
    fetch(`${ENGINE}/sessions`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: id, title: "新对话" }),
    }).finally(() => {
      if (project) assignToProject(project, id);
      setActive(id);
      setTitle("新对话");
    });
  };

  const commands = useMemo<Cmd[]>(
    () => [
      { id: "new", label: "＋ 新对话", run: () => newSession() },
      {
        id: "mode",
        label: mode === "dark" ? "切换到亮色" : "切换到暗色",
        run: () => setMode(mode === "dark" ? "light" : "dark"),
      },
      { id: "right", label: "开/关 右栏（文件/浏览器）", run: () => setRightOpen((v) => !v) },
      { id: "left", label: "开/关 左栏", run: () => setLeftOpen((v) => !v) },
      { id: "plugins", label: "插件 / 技能面板", run: () => setSkillsOpen(true) },
      { id: "sites", label: "站点 / 设置（MCP·资源）", run: () => setSettingsOpen(true) },
    ],
    [mode, setMode],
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
    <>
      <AppShell
        variant="surface"
        contentPadding={0}
        height="fill"
        sideNav={
          leftOpen ? (
            <LeftNav
              active={active}
              onSelect={switchSession}
              onNew={newSession}
              running={running}
              onSearch={() => setPaletteOpen(true)}
              onScheduled={() => setPaletteOpen(true)}
              onPlugins={() => setSkillsOpen(true)}
              onSites={() => setSettingsOpen(true)}
            />
          ) : undefined
        }
      >
        <Layout
          height="fill"
          content={
            <ChatPane
              sessionId={active}
              onRunningChange={setRun}
              onOpenSettings={() => setSettingsOpen(true)}
            />
          }
          end={
            rightOpen ? (
              <LayoutPanel hasDivider width={360} isScrollable={false} label="文件 / 浏览器">
                <DataPanel sessionId={active} />
              </LayoutPanel>
            ) : undefined
          }
        />
      </AppShell>

      <SettingsDrawer open={settingsOpen} onClose={() => setSettingsOpen(false)} sessionId={active} />
      <SkillsDrawer open={skillsOpen} onClose={() => setSkillsOpen(false)} sessionId={active} />
      <CommandPalette
        open={paletteOpen}
        onClose={() => setPaletteOpen(false)}
        actions={commands}
        onSelectSession={switchSession}
      />
    </>
  );
}
