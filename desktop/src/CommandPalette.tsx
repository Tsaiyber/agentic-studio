import { useEffect, useMemo, useRef, useState } from "react";

const ENGINE = "http://127.0.0.1:8765";

export interface Cmd {
  id: string;
  label: string;
  run: () => void;
}
interface SessionRow {
  session_id: string;
  title?: string;
}

// ⌘K 命令面板：静态动作 + 动态会话切换；搜索 / 方向键 / Enter 执行 / Esc 关。手搓不引 cmdk。
export function CommandPalette({
  open,
  onClose,
  actions,
  onSelectSession,
}: {
  open: boolean;
  onClose: () => void;
  actions: Cmd[];
  onSelectSession: (id: string, title: string) => void;
}) {
  const [q, setQ] = useState("");
  const [sel, setSel] = useState(0);
  const [sessions, setSessions] = useState<SessionRow[]>([]);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!open) return;
    setQ("");
    setSel(0);
    fetch(`${ENGINE}/sessions`)
      .then((r) => r.json())
      .then((d) => setSessions(d.sessions ?? []))
      .catch(() => setSessions([]));
    // autofocus（autoFocus 属性偶发失效，手动兜底）
    const t = setTimeout(() => inputRef.current?.focus(), 0);
    return () => clearTimeout(t);
  }, [open]);

  const cmds = useMemo<Cmd[]>(
    () => [
      ...actions,
      ...sessions.map((s) => ({
        id: `sess-${s.session_id}`,
        label: `切换会话 · ${s.title || s.session_id}`,
        run: () => onSelectSession(s.session_id, s.title || s.session_id),
      })),
    ],
    [actions, sessions, onSelectSession],
  );

  const filtered = useMemo(
    () => cmds.filter((c) => c.label.toLowerCase().includes(q.toLowerCase())),
    [cmds, q],
  );
  const clampedSel = Math.min(sel, Math.max(0, filtered.length - 1));

  if (!open) return null;

  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setSel((s) => Math.min(s + 1, filtered.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setSel((s) => Math.max(s - 1, 0));
    } else if (e.key === "Enter") {
      e.preventDefault();
      const c = filtered[clampedSel];
      if (c) {
        c.run();
        onClose();
      }
    } else if (e.key === "Escape") {
      onClose();
    }
  };

  return (
    <div className="modal-scrim" onClick={onClose}>
      <div className="cmdk" onClick={(e) => e.stopPropagation()}>
        <input
          ref={inputRef}
          className="cmdk-input"
          placeholder="命令 / 搜索会话…"
          value={q}
          onChange={(e) => {
            setQ(e.target.value);
            setSel(0);
          }}
          onKeyDown={onKey}
        />
        <ul className="cmdk-list">
          {filtered.map((c, i) => (
            <li
              key={c.id}
              className={i === clampedSel ? "sel" : ""}
              onMouseEnter={() => setSel(i)}
              onClick={() => {
                c.run();
                onClose();
              }}
            >
              {c.label}
            </li>
          ))}
          {!filtered.length && <li className="dim">无匹配</li>}
        </ul>
      </div>
    </div>
  );
}
