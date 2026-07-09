import { HttpAgent, type Message, randomUUID } from "@ag-ui/client";
import { Avatar } from "@astryxdesign/core/Avatar";
import { Banner } from "@astryxdesign/core/Banner";
import { Button } from "@astryxdesign/core/Button";
import {
  ChatComposer,
  ChatComposerInput,
  type ChatComposerInputHandle,
  ChatLayout,
  ChatMessage,
  ChatMessageBubble,
  ChatMessageList,
  ChatToolCalls,
} from "@astryxdesign/core/Chat";
import { Collapsible } from "@astryxdesign/core/Collapsible";
import { Dialog } from "@astryxdesign/core/Dialog";
import { DropdownMenu } from "@astryxdesign/core/DropdownMenu";
import { EmptyState } from "@astryxdesign/core/EmptyState";
import { HStack, VStack } from "@astryxdesign/core/Layout";
import { Markdown } from "@astryxdesign/core/Markdown";
import { Text } from "@astryxdesign/core/Text";
import { TextInput } from "@astryxdesign/core/TextInput";
import { createStaticSource } from "@astryxdesign/core/Typeahead";
import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from "react";

import * as Ic from "./icons";

const ENGINE = "http://127.0.0.1:8765";

interface ApprovalReq {
  req_id: string;
  name: string;
  args?: unknown;
}
type ToolCall = { id: string; function: { name: string; arguments: string } };
type Usage = { input: number; output: number; cost: number | null; model?: string };
type Mount = { prefix: string; kind?: string };
type Plugin = { name: string; description: string };

// 工具参数里挑一个「目标」串（路径/命令/查询）给 ChatToolCalls 的 target 显示
const firstArg = (argsJson: string): string | undefined => {
  try {
    const o = JSON.parse(argsJson || "{}");
    const v = Object.values(o).find((x) => typeof x === "string" && x.length);
    return typeof v === "string" ? v.slice(0, 80) : undefined;
  } catch {
    return undefined;
  }
};

export function ChatPane({
  sessionId,
  onRunningChange,
  onOpenSettings,
}: {
  sessionId: string;
  onRunningChange?: (running: boolean) => void;
  onOpenSettings?: () => void;
}) {
  // 自管 AG-UI agent，直连 /agui（与旧 CopilotChat 同一端点，逻辑不变）。
  const agent = useMemo(() => new HttpAgent({ url: `${ENGINE}/agui` }), []);
  const [, force] = useReducer((x: number) => x + 1, 0);
  const inputRef = useRef<ChatComposerInputHandle>(null);
  const [input, setInput] = useState("");
  const [running, setRunning] = useState(false);
  const [approval, setApproval] = useState<ApprovalReq | null>(null);
  const [usage, setUsage] = useState<Usage | null>(null);
  const [sessionCost, setSessionCost] = useState(0);
  const [model, setModel] = useState("");
  const [mounts, setMounts] = useState<Mount[]>([]);
  const [plugins, setPlugins] = useState<Plugin[]>([]);
  const [caps, setCaps] = useState<string[]>([]);
  const [dlg, setDlg] = useState<null | { kind: "db" | "url"; value: string }>(null);

  // 订阅一次：消息变化重渲染；run 生命周期上报运行态；usage / approval_request。
  useEffect(() => {
    const sub = agent.subscribe({
      onMessagesChanged: () => force(),
      onRunStartedEvent: () => {
        setRunning(true);
        onRunningChange?.(true);
      },
      onRunFinishedEvent: () => {
        setRunning(false);
        onRunningChange?.(false);
      },
      onRunFailed: () => {
        setRunning(false);
        onRunningChange?.(false);
      },
      onCustomEvent: ({ event }) => {
        if (event?.name === "approval_request" && event.value) {
          setApproval(event.value as ApprovalReq);
        } else if (event?.name === "usage" && event.value) {
          const u = event.value as Usage;
          setUsage(u);
          if (typeof u.cost === "number") {
            const c = u.cost;
            setSessionCost((prev) => prev + c);
          }
        }
      },
    });
    return () => sub.unsubscribe();
  }, [agent, onRunningChange]);

  const refreshMounts = useCallback(() => {
    fetch(`${ENGINE}/sessions/${sessionId}/resources`)
      .then((r) => r.json())
      .then((d) => {
        const ms: Mount[] = (d.mounts ?? []).map((m: { prefix: string; kind?: string }) => ({
          prefix: m.prefix,
          kind: m.kind,
        }));
        const dbs: Mount[] = (d.db ?? []).map((x: { alias: string }) => ({
          prefix: `/db/${x.alias}`,
          kind: "db",
        }));
        setMounts([...ms, ...dbs]);
      })
      .catch(() => {});
  }, [sessionId]);

  // 切会话：threadId + 历史 + 模型/能力 + 已挂资源 + 插件目录 + 清用量。
  useEffect(() => {
    agent.threadId = sessionId;
    setUsage(null);
    setSessionCost(0);
    fetch(`${ENGINE}/sessions/${sessionId}/config`)
      .then((r) => r.json())
      .then((d) => {
        setModel(d.model || "");
        setCaps(d.capabilities ?? []);
      })
      .catch(() => {});
    fetch(`${ENGINE}/sessions/${sessionId}/skills`)
      .then((r) => r.json())
      .then((d: { builtin?: { name: string; kind: string; description: string }[] }) =>
        setPlugins((d.builtin ?? []).filter((u) => u.kind === "plugin")),
      )
      .catch(() => {});
    refreshMounts();
    let cancelled = false;
    fetch(`${ENGINE}/sessions/${sessionId}/history`)
      .then((r) => r.json())
      .then((d) => {
        if (cancelled) return;
        const msgs = (d.history ?? []).map(
          (m: { role: string; content: string }, i: number) =>
            ({ id: `${sessionId}-${i}`, role: m.role, content: m.content }) as Message,
        );
        agent.setMessages(msgs);
        force();
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [sessionId, agent, refreshMounts]);

  // 运行中发消息 = 软中断注入（注入点 D，下次模型调用前并进 messages），不开新回合。
  // 这是「用户是低频采样控制器」的入口：不必等回合跑完才能纠偏。
  const send = (text: string) => {
    const t = text.trim();
    if (!t) return;
    agent.addMessage({ id: randomUUID(), role: "user", content: t } as Message);
    setInput("");
    if (running) {
      fetch(`${ENGINE}/sessions/${sessionId}/interrupt`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: t }),
      }).catch(() => {});
      force();
      return;
    }
    agent.runAgent().catch(() => {});
  };

  // 停止：断流之外**还要**告诉引擎取消，否则工作线程会把整回合跑完（继续烧 token / 写工作区）。
  const stop = () => {
    agent.abortRun();
    fetch(`${ENGINE}/sessions/${sessionId}/cancel`, { method: "POST" }).catch(() => {});
  };

  const decide = (decision: "allow" | "deny") => {
    const req = approval;
    setApproval(null);
    if (!req) return;
    fetch(`${ENGINE}/sessions/${sessionId}/approve`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ req_id: req.req_id, decision }),
    }).catch(() => {});
  };

  // 挂资源 → 用返回结果算出**新挂的 VFS 路径**（/loaded/<名> 或 /db/<alias>），把它作为 token 插进输入框。
  // 关键：token 值必须是 agent 能读的 VFS 路径，而非宿主路径或裸名——否则 agent 在 / 下找不到。+ 和 @ 都落这条。
  const addSource = useCallback(
    (source: string, name: string) => {
      const before = new Set(mounts.map((m) => m.prefix));
      fetch(`${ENGINE}/sessions/${sessionId}/resources`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ source, name }),
      })
        .then((r) => r.json())
        .then((d) => {
          const ms: Mount[] = ((d.mounts ?? []) as { prefix: string; kind?: string }[]).map(
            (m) => ({ prefix: m.prefix, kind: m.kind }),
          );
          const dbs: Mount[] = ((d.db ?? []) as { alias: string }[]).map((x) => ({
            prefix: `/db/${x.alias}`,
            kind: "db",
          }));
          setMounts([...ms, ...dbs]);
          const added =
            [...ms, ...dbs].map((m) => m.prefix).find((p) => !before.has(p)) ?? `/loaded/${name}`;
          inputRef.current?.insertToken({ value: `${added} `, label: name });
        })
        .catch(() => {});
    },
    [sessionId, mounts],
  );

  // 「+」的文件夹/文件 → 本机原生选择框（/pick）→ 挂载。
  const pickAndAdd = useCallback(
    async (kind: "folder" | "file") => {
      try {
        const r = await fetch(`${ENGINE}/pick`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ kind }),
        });
        const { path } = (await r.json()) as { path: string | null };
        if (!path) return;
        const name = path.split(/[\\/]/).filter(Boolean).pop() || path;
        addSource(path, name);
      } catch {
        /* 取消/无 GUI */
      }
    },
    [addSource],
  );

  const enablePlugin = useCallback(
    (name: string) => {
      const next = caps.includes(name) ? caps : [...caps, name];
      setCaps(next);
      fetch(`${ENGINE}/sessions/${sessionId}/config`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ capabilities: next }),
      }).catch(() => {});
    },
    [caps, sessionId],
  );

  const submitDlg = () => {
    if (!dlg?.value.trim()) return;
    const name =
      dlg.kind === "db" ? "db" : dlg.value.trim().split(/[/]/).filter(Boolean).pop() || "link";
    addSource(dlg.value.trim(), name);
    setDlg(null);
  };

  // 「+」下拉菜单（照 Codex）：添加 段 + 插件 段
  const addItems = useMemo(() => {
    const items: Array<Record<string, unknown>> = [
      {
        type: "section",
        title: "添加",
        items: [
          { label: "文件夹", icon: Ic.Folder, onClick: () => pickAndAdd("folder") },
          { label: "文件", icon: Ic.Files, onClick: () => pickAndAdd("file") },
          { label: "数据库 (DSN)", icon: Ic.Sites, onClick: () => setDlg({ kind: "db", value: "" }) },
          { label: "链接 / git", icon: Ic.Globe, onClick: () => setDlg({ kind: "url", value: "" }) },
        ],
      },
    ];
    if (plugins.length) {
      items.push({
        type: "section",
        title: "插件",
        items: plugins.map((p) => ({
          label: p.name,
          icon: Ic.Plugin,
          isDisabled: caps.includes(p.name),
          onClick: () => enablePlugin(p.name),
        })),
      });
    }
    return items;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [plugins, caps, pickAndAdd, enablePlugin]);

  // @ 引用已挂资源 → 插入 token（与 + 同效果，都体现在对话框里）
  const atSource = useMemo(
    () =>
      createStaticSource(
        mounts.map((m) => ({
          id: m.prefix,
          label: m.prefix.replace(/^\/loaded\//, "").replace(/^\/db\//, "db:"),
        })),
      ),
    [mounts],
  );

  // 工具结果按 toolCallId 归集，渲染时贴回对应调用。
  const messages = agent.messages;
  const resultOf: Record<string, string> = {};
  messages.forEach((m) => {
    if (m.role === "tool") {
      const tm = m as unknown as { toolCallId?: string; content?: string };
      if (tm.toolCallId) resultOf[tm.toolCallId] = tm.content ?? "";
    }
  });

  const rows = messages
    .map((m, i) => {
      if (m.role === "user") {
        return (
          <ChatMessage key={i} sender="user">
            <ChatMessageBubble>{typeof m.content === "string" ? m.content : ""}</ChatMessageBubble>
          </ChatMessage>
        );
      }
      // 模型的思考（Anthropic thinking / DeepSeek reasoning_content）——默认折叠，想看再展开
      if ((m.role as string) === "reasoning") {
        const think = typeof m.content === "string" ? m.content : "";
        if (!think.trim()) return null;
        return (
          <ChatMessage key={i} sender="assistant">
            <ChatMessageBubble variant="ghost">
              <Collapsible
                trigger={
                  <Text type="supporting" size="2xs" color="secondary">
                    思考{running && i === messages.length - 1 ? "中…" : ""}
                  </Text>
                }
              >
                <Text type="supporting" size="2xs" color="secondary">
                  {think}
                </Text>
              </Collapsible>
            </ChatMessageBubble>
          </ChatMessage>
        );
      }
      if (m.role === "assistant") {
        const isLast = i === messages.length - 1;
        const calls = (m as unknown as { toolCalls?: ToolCall[] }).toolCalls;
        const content = typeof m.content === "string" ? m.content : "";
        return (
          <ChatMessage key={i} sender="assistant" avatar={<Avatar name="AI" />}>
            {content ? (
              <ChatMessageBubble variant="ghost">
                <Markdown isStreaming={running && isLast} density="compact">
                  {content}
                </Markdown>
              </ChatMessageBubble>
            ) : null}
            {calls?.length ? (
              <ChatToolCalls
                calls={calls.map((tc) => ({
                  name: tc.function.name,
                  status: (tc.id in resultOf ? "complete" : running ? "running" : "complete") as
                    | "complete"
                    | "running",
                  target: firstArg(tc.function.arguments),
                  resultDetail: tc.id in resultOf ? resultOf[tc.id] : undefined,
                }))}
              />
            ) : null}
          </ChatMessage>
        );
      }
      return null;
    })
    .filter(Boolean);

  return (
    <>
      <div className="chat-fill">
        <ChatLayout
          composer={
            <ChatComposer
              value={input}
              onChange={setInput}
              onSubmit={send}
              onStop={stop}
              isStopShown={running}
              placeholder="给 agent 发消息…"
              density="spacious"
              headerContext={
                usage ? (
                  <Text type="supporting" size="2xs" color="secondary">
                    ↑{usage.input} ↓{usage.output}
                    {sessionCost > 0 ? ` · ≈$${sessionCost.toFixed(4)}` : ""}
                  </Text>
                ) : undefined
              }
              footerActions={
                <Button
                  variant="ghost"
                  label={model ? model.split(":").pop() || model : "模型"}
                  onClick={() => onOpenSettings?.()}
                />
              }
              headerActions={
                <DropdownMenu
                  button={{ label: "＋", variant: "ghost" }}
                  hasChevron={false}
                  // eslint-disable-next-line @typescript-eslint/no-explicit-any
                  items={addItems as any}
                />
              }
              input={
                <ChatComposerInput
                  handleRef={inputRef}
                  value={input}
                  onChange={setInput}
                  onSubmit={send}
                  placeholder={
                    running
                      ? "运行中 · Enter 插话（软中断，下一步生效）· ⏹ 停止"
                      : "给 agent 发消息…（Enter 发送 · @ 引用已挂资源）"
                  }
                  triggers={[
                    {
                      character: "@",
                      searchSource: atSource,
                      onSelect: (item) => ({ value: `${item.id} `, label: item.label }),
                    },
                  ]}
                />
              }
            />
          }
        >
          {approval && (
            <VStack gap={1} padding={2}>
              <Banner
                status="warning"
                title={`需要批准 · 工具「${approval.name}」`}
                description="120s 未决自动拒绝"
              />
              <HStack gap={2}>
                <Button label="允许" onClick={() => decide("allow")} />
                <Button label="拒绝" variant="secondary" onClick={() => decide("deny")} />
              </HStack>
            </VStack>
          )}
          <ChatMessageList
            density="spacious"
            isStreaming={running}
            emptyState={
              <EmptyState
                title="开始新对话"
                description="给 agent 发条消息，或用 ＋ / @ 把文件夹 · 文件 · DB · 链接加进 workspace。"
              />
            }
          >
            {rows}
          </ChatMessageList>
        </ChatLayout>
      </div>

      {dlg && (
        <Dialog isOpen onOpenChange={(o) => !o && setDlg(null)} width={460} purpose="form">
          <VStack gap={3} padding={4}>
            <Text type="large" weight="bold">
              {dlg.kind === "db" ? "添加数据库（postgres DSN）" : "添加链接 / git"}
            </Text>
            <TextInput
              label="来源"
              isLabelHidden
              value={dlg.value}
              onChange={(v) => setDlg({ ...dlg, value: v })}
              onKeyDown={(e) => e.key === "Enter" && submitDlg()}
              placeholder={
                dlg.kind === "db" ? "postgres://user:pass@host:5432/db" : "https://… 或 git 仓库 URL"
              }
            />
            <HStack gap={2}>
              <Button label="挂载" onClick={submitDlg} />
              <Button label="取消" variant="secondary" onClick={() => setDlg(null)} />
            </HStack>
          </VStack>
        </Dialog>
      )}
    </>
  );
}
