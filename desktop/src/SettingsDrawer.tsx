import { Button } from "@astryxdesign/core/Button";
import { Dialog } from "@astryxdesign/core/Dialog";
import { Icon } from "@astryxdesign/core/Icon";
import { IconButton } from "@astryxdesign/core/IconButton";
import { HStack, VStack } from "@astryxdesign/core/Layout";
import { List, ListItem } from "@astryxdesign/core/List";
import { SegmentedControl, SegmentedControlItem } from "@astryxdesign/core/SegmentedControl";
import { Selector } from "@astryxdesign/core/Selector";
import { Text } from "@astryxdesign/core/Text";
import { TextInput } from "@astryxdesign/core/TextInput";
import { useCallback, useEffect, useState } from "react";

import { type Mode, useMode } from "./mode";

const ENGINE = "http://127.0.0.1:8765";

interface Mcp {
  name: string;
  command: string;
  args?: string[];
}
interface ModelInfo {
  id: string;
  tier: string;
  available: boolean;
}

// 设置（Astryx Dialog）：只留 模型 + MCP/站点；插件·技能在左栏「插件」里管，这里不设。
export function SettingsDrawer({
  open,
  onClose,
  sessionId,
}: {
  open: boolean;
  onClose: () => void;
  sessionId: string;
}) {
  const { mode, setMode } = useMode();
  const [model, setModel] = useState("");
  const [mcp, setMcp] = useState<Mcp[]>([]);
  const [models, setModels] = useState<ModelInfo[]>([]);
  const [busy, setBusy] = useState(false);
  const [form, setForm] = useState({ name: "", command: "", args: "" });

  const load = useCallback(() => {
    fetch(`${ENGINE}/sessions/${sessionId}/config`)
      .then((r) => r.json())
      .then((c: { model: string }) => setModel(c.model))
      .catch(() => {});
    fetch(`${ENGINE}/sessions/${sessionId}/mcp`)
      .then((r) => r.json())
      .then((d) => setMcp(d.mcp ?? []))
      .catch(() => {});
    fetch(`${ENGINE}/models`)
      .then((r) => r.json())
      .then((d: { models?: ModelInfo[] }) => setModels(d.models ?? []))
      .catch(() => {});
  }, [sessionId]);
  useEffect(() => {
    if (open) load();
  }, [open, load]);

  const pickModel = (id: string) => {
    if (!id) return;
    setModel(id);
    setBusy(true);
    fetch(`${ENGINE}/sessions/${sessionId}/config`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ model: id }),
    })
      .then((r) => r.json())
      .then((c: { model: string }) => setModel(c.model))
      .catch(() => {})
      .finally(() => setBusy(false));
  };

  const addMcp = () => {
    if (!form.name.trim() || !form.command.trim()) return;
    setBusy(true);
    const args = form.args.trim() ? form.args.trim().split(/\s+/) : undefined;
    fetch(`${ENGINE}/sessions/${sessionId}/mcp`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: form.name.trim(), command: form.command.trim(), args }),
    })
      .then((r) => r.json())
      .then((d) => {
        setMcp(d.mcp ?? []);
        setForm({ name: "", command: "", args: "" });
      })
      .catch(() => {})
      .finally(() => setBusy(false));
  };
  const removeMcp = (name: string) => {
    setBusy(true);
    fetch(`${ENGINE}/sessions/${sessionId}/mcp?name=${encodeURIComponent(name)}`, {
      method: "DELETE",
    })
      .then((r) => r.json())
      .then((d) => setMcp(d.mcp ?? []))
      .catch(() => {})
      .finally(() => setBusy(false));
  };

  const modelOptions = models.map((m) => ({
    value: m.id,
    label: `${m.id} · ${m.tier}${m.available ? "" : "（无 key）"}`,
    disabled: !m.available,
  }));

  return (
    <Dialog isOpen={open} onOpenChange={(o) => !o && onClose()} width={480} purpose="form">
      <VStack gap={4} padding={4}>
        <HStack>
          <Text type="large" weight="bold">
            设置{busy ? " · …" : ""}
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

        <VStack gap={2}>
          <Text type="label">外观</Text>
          <SegmentedControl
            label="外观模式"
            value={mode}
            onChange={(v) => setMode(v as Mode)}
            size="sm"
          >
            <SegmentedControlItem value="light" label="亮色" />
            <SegmentedControlItem value="dark" label="暗色" />
          </SegmentedControl>
        </VStack>

        <VStack gap={2}>
          <Selector
            label="模型"
            options={modelOptions}
            value={models.some((m) => m.id === model) ? model : undefined}
            onChange={pickModel}
            placeholder={model || "选择模型…"}
            hasSearch
          />
        </VStack>

        <VStack gap={2}>
          <Text type="label">MCP 服务器 / 站点（stdio）</Text>
          <TextInput
            label="名称"
            isLabelHidden
            placeholder="名称"
            value={form.name}
            onChange={(v) => setForm({ ...form, name: v })}
          />
          <TextInput
            label="命令"
            isLabelHidden
            placeholder="命令，如 npx"
            value={form.command}
            onChange={(v) => setForm({ ...form, command: v })}
          />
          <HStack gap={2}>
            <div style={{ flex: 1 }}>
              <TextInput
                label="参数"
                isLabelHidden
                placeholder="参数（空格分隔），如 -y server-x"
                value={form.args}
                onChange={(v) => setForm({ ...form, args: v })}
              />
            </div>
            <Button label="挂载" onClick={addMcp} isDisabled={busy} />
          </HStack>

          {mcp.length ? (
            <List density="compact">
              {mcp.map((m) => (
                <ListItem
                  key={m.name}
                  label={m.name}
                  description={`${m.command} ${(m.args ?? []).join(" ")}`.trim()}
                  endContent={
                    <IconButton
                      label="卸载"
                      icon={<Icon icon="close" />}
                      size="sm"
                      variant="ghost"
                      onClick={() => removeMcp(m.name)}
                    />
                  }
                />
              ))}
            </List>
          ) : (
            <Text type="supporting" size="2xs" color="secondary">
              （未挂 MCP）
            </Text>
          )}
        </VStack>
      </VStack>
    </Dialog>
  );
}
