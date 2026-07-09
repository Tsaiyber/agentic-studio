import { Dialog } from "@astryxdesign/core/Dialog";
import { Icon } from "@astryxdesign/core/Icon";
import { IconButton } from "@astryxdesign/core/IconButton";
import { HStack, VStack } from "@astryxdesign/core/Layout";
import { List, ListItem } from "@astryxdesign/core/List";
import { Text } from "@astryxdesign/core/Text";
import { useCallback, useEffect, useState } from "react";

// 插件 / 技能面板（Astryx Dialog）：内置 工作流/能力/plugin + 本会话 agent 自造的 skill（可删）。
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

  const group = (title: string, kind: string) => {
    const items = builtin.filter((u) => u.kind === kind);
    if (!items.length) return null;
    return (
      <VStack gap={1}>
        <Text type="label">{title}</Text>
        <List density="compact">
          {items.map((u) => (
            <ListItem key={u.name} label={u.name} description={u.description} />
          ))}
        </List>
      </VStack>
    );
  };

  return (
    <Dialog isOpen={open} onOpenChange={(o) => !o && onClose()} width={520} maxHeight="80vh">
      <VStack gap={4} padding={4}>
        <HStack>
          <Text type="large" weight="bold">
            插件 / 技能
          </Text>
          <div style={{ marginLeft: "auto" }}>
            <IconButton
              label="关闭"
              icon={<Icon icon="close" />}
              size="sm"
              variant="ghost"
              onClick={onClose}
            />
          </div>
        </HStack>

        <VStack gap={1}>
          <Text type="label">会话技能（agent 自造 / 加载）</Text>
          {session.length === 0 ? (
            <Text type="supporting" size="2xs" color="secondary">
              （本会话还没自造 skill —— 挂 skills 能力后 agent 可用 create_skill）
            </Text>
          ) : (
            <List density="compact">
              {session.map((s) => (
                <ListItem
                  key={s.name}
                  label={s.name}
                  description={s.description}
                  endContent={
                    <IconButton
                      label="删除会话技能"
                      icon={<Icon icon="close" />}
                      size="sm"
                      variant="ghost"
                      onClick={() => del(s.name)}
                    />
                  }
                />
              ))}
            </List>
          )}
        </VStack>

        {group("工作流", "workflow")}
        {group("能力", "capability")}
        {group("领域 plugin", "plugin")}
      </VStack>
    </Dialog>
  );
}
