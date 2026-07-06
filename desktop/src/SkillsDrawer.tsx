import { useCallback, useEffect, useState } from "react";

// 技能面板（参考 claudecodeui 的 skills panel）：内置能力/工作流/plugin + 本会话自造/加载的 skill。
// 补齐自扩展能力的 UI 闭环——agent 用 create_skill/load_skill 造的 skill 在此可见、可删。
const ENGINE = "http://127.0.0.1:8765";

interface Unit {
  name: string;
  kind: string;
  description: string;
}
interface SessionSkill {
  name: string;
  description: string;
}

export function SkillsDrawer({
  open,
  onClose,
  sessionId,
}: {
  open: boolean;
  onClose: () => void;
  sessionId: string;
}) {
  const [builtin, setBuiltin] = useState<Unit[]>([]);
  const [session, setSession] = useState<SessionSkill[]>([]);

  const load = useCallback(() => {
    fetch(`${ENGINE}/sessions/${sessionId}/skills`)
      .then((r) => r.json())
      .then((d: { builtin?: Unit[]; session?: SessionSkill[] }) => {
        setBuiltin(d.builtin ?? []);
        setSession(d.session ?? []);
      })
      .catch(() => {});
  }, [sessionId]);
  useEffect(() => {
    if (open) load();
  }, [open, load]);

  const del = (name: string) => {
    fetch(`${ENGINE}/sessions/${sessionId}/skills/${encodeURIComponent(name)}`, {
      method: "DELETE",
    })
      .then(() => load())
      .catch(() => {});
  };

  if (!open) return null;
  const group = (title: string, kind: string) => {
    const items = builtin.filter((u) => u.kind === kind);
    if (!items.length) return null;
    return (
      <div className="sec">
        <div className="sec-h">{title}</div>
        {items.map((u) => (
          <div className="unit" key={u.name}>
            <div className="unit-name">{u.name}</div>
            <div className="unit-desc">{u.description}</div>
          </div>
        ))}
      </div>
    );
  };

  return (
    <>
      <div className="drawer-scrim" onClick={onClose} />
      <div className="drawer">
        <div className="sec-h" style={{ marginTop: 0 }}>
          技能
          <button className="mini" onClick={onClose}>
            ✕
          </button>
        </div>

        <div className="sec">
          <div className="sec-h">会话技能（agent 自造 / 加载）</div>
          {session.length === 0 && (
            <div className="dim">（本会话还没自造 skill —— 挂 skills 能力后 agent 可用 create_skill）</div>
          )}
          {session.map((s) => (
            <div className="unit" key={s.name}>
              <div className="unit-name">
                {s.name}
                <button className="mini" title="删除会话技能" onClick={() => del(s.name)}>
                  ✕
                </button>
              </div>
              <div className="unit-desc">{s.description}</div>
            </div>
          ))}
        </div>

        {group("工作流", "workflow")}
        {group("能力", "capability")}
        {group("领域 plugin", "plugin")}
      </div>
    </>
  );
}
