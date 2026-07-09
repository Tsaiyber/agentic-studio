import { CommandPalette as AxCommandPalette } from "@astryxdesign/core/CommandPalette";
import { createStaticSource } from "@astryxdesign/core/Typeahead";
import { useEffect, useMemo, useState } from "react";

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

// ⌘K 命令面板（Astryx CommandPalette）：命令 + 对话，按 auxiliaryData.group 自动分组。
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
  const [sessions, setSessions] = useState<SessionRow[]>([]);

  useEffect(() => {
    if (!open) return;
    fetch(`${ENGINE}/sessions`)
      .then((r) => r.json())
      .then((d) => setSessions(d.sessions ?? []))
      .catch(() => {});
  }, [open]);

  const items = useMemo(
    () => [
      ...actions.map((a) => ({
        id: `cmd:${a.id}`,
        label: a.label,
        auxiliaryData: { group: "命令" },
      })),
      ...sessions.map((s) => ({
        id: `sess:${s.session_id}`,
        label: s.title || s.session_id,
        auxiliaryData: { group: "对话" },
      })),
    ],
    [actions, sessions],
  );

  const source = useMemo(() => createStaticSource(items), [items]);

  const pick = (value: string) => {
    if (value.startsWith("cmd:")) {
      actions.find((a) => `cmd:${a.id}` === value)?.run();
    } else if (value.startsWith("sess:")) {
      const id = value.slice("sess:".length);
      onSelectSession(id, sessions.find((s) => s.session_id === id)?.title || id);
    }
    onClose();
  };

  return (
    <AxCommandPalette
      isOpen={open}
      onOpenChange={(o) => !o && onClose()}
      searchSource={source}
      onValueChange={pick}
      label="命令面板"
      emptySearchText="无匹配"
      emptyBootstrapText="输入以搜索命令或对话"
    />
  );
}
