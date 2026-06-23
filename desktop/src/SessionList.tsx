import { useCallback, useEffect, useState } from "react";

const ENGINE = "http://127.0.0.1:8765";

interface Sess {
  session_id: string;
  title?: string;
}

export function SessionList({
  active,
  onSelect,
}: {
  active: string;
  onSelect: (id: string, title: string) => void;
}) {
  const [list, setList] = useState<Sess[]>([]);

  const refresh = useCallback(() => {
    fetch(`${ENGINE}/sessions`)
      .then((r) => r.json())
      .then((d) => setList(d.sessions ?? []))
      .catch(() => {});
  }, []);
  useEffect(refresh, [refresh]);

  const create = () => {
    const id = (crypto.randomUUID?.() ?? `s${Date.now()}`).slice(0, 8);
    fetch(`${ENGINE}/sessions`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: id, title: "新会话" }),
    })
      .then(() => {
        refresh();
        onSelect(id, "新会话");
      })
      .catch(() => {});
  };

  return (
    <aside className="panel left">
      <div className="sec-h" style={{ marginTop: 0 }}>
        会话
        <button className="mini" onClick={create} title="新会话">
          ＋
        </button>
      </div>
      <ul className="tree">
        {list.map((s) => (
          <li
            key={s.session_id}
            className={s.session_id === active ? "active" : ""}
            onClick={() => onSelect(s.session_id, s.title || s.session_id)}
            title={s.session_id}
          >
            💬 {s.title || s.session_id}
          </li>
        ))}
        {!list.length && <li className="dim">（无会话）</li>}
      </ul>
    </aside>
  );
}
