import { Avatar } from "@astryxdesign/core/Avatar";
import { IconButton } from "@astryxdesign/core/IconButton";
import { HStack, VStack } from "@astryxdesign/core/Layout";
import { SideNav, SideNavHeading, SideNavItem, SideNavSection } from "@astryxdesign/core/SideNav";
import { Text } from "@astryxdesign/core/Text";
import { useCallback, useEffect, useMemo, useState } from "react";

import * as Ic from "./icons";

// 左栏（Astryx SideNav，参考 Codex/Claude Code）：导航项 + 项目树（项目下挂对话）+ workspace 页脚。
const ENGINE = "http://127.0.0.1:8765";

interface Sess {
  session_id: string;
  title?: string;
}

// 项目→会话映射：前端组织（localStorage），先跑通层级；后续可落后端。
type ProjMap = Record<string, string[]>;
const PKEY = "as.projects";
const loadProjects = (): ProjMap => {
  try {
    return JSON.parse(localStorage.getItem(PKEY) || "{}");
  } catch {
    return {};
  }
};
const saveProjects = (m: ProjMap) => localStorage.setItem(PKEY, JSON.stringify(m));

export function LeftNav({
  active,
  onSelect,
  onNew,
  running,
  onSearch,
  onScheduled,
  onPlugins,
  onSites,
}: {
  active: string;
  onSelect: (id: string, title: string) => void;
  onNew: (project?: string) => void;
  running: boolean;
  onSearch: () => void;
  onScheduled: () => void;
  onPlugins: () => void;
  onSites: () => void;
}) {
  const [sessions, setSessions] = useState<Sess[]>([]);
  const [projects, setProjects] = useState<ProjMap>(loadProjects());

  const refresh = useCallback(() => {
    fetch(`${ENGINE}/sessions`)
      .then((r) => r.json())
      .then((d) => setSessions(d.sessions ?? []))
      .catch(() => {});
  }, []);
  useEffect(refresh, [refresh, active]);
  // 别处归类了新对话 → active 变化时重读项目映射
  useEffect(() => setProjects(loadProjects()), [active]);

  const titleOf = useMemo(() => {
    const m: Record<string, string> = {};
    sessions.forEach((s) => (m[s.session_id] = s.title || s.session_id));
    return m;
  }, [sessions]);

  const assigned = new Set(Object.values(projects).flat());
  const loose = sessions.filter((s) => !assigned.has(s.session_id));

  const addProject = () => {
    const name = prompt("项目名？");
    if (!name?.trim()) return;
    const next = { ...projects, [name.trim()]: projects[name.trim()] ?? [] };
    setProjects(next);
    saveProjects(next);
  };

  const conv = (id: string) => (
    <SideNavItem
      key={id}
      label={titleOf[id] || id}
      isSelected={id === active}
      onClick={() => onSelect(id, titleOf[id] || id)}
    />
  );

  return (
    <SideNav
      header={<SideNavHeading heading="Agentic Studio" icon={<Ic.Spark />} subheading="workspace" />}
      footer={
        <HStack gap={2} padding={2}>
          <Avatar name="WorkSpace" />
          <VStack gap={0}>
            <Text type="label">WorkSpace</Text>
            <Text type="supporting" size="2xs">
              Business
            </Text>
          </VStack>
        </HStack>
      }
    >
      <SideNavItem
        label="新对话"
        icon={Ic.Compose}
        onClick={() => onNew()}
        isDisabled={running}
      />
      <SideNavItem label="搜索" icon="search" onClick={onSearch} />
      <SideNavItem label="已安排" icon="calendar" onClick={onScheduled} />
      <SideNavItem label="插件" icon={Ic.Plugin} onClick={onPlugins} />
      <SideNavItem label="站点" icon={Ic.Sites} onClick={onSites} />

      <SideNavSection
        title="项目"
        endContent={
          <IconButton label="新建项目" icon={<Ic.Plus />} variant="ghost" size="sm" onClick={addProject} />
        }
      >
        {Object.keys(projects).map((proj) => (
          <SideNavItem
            key={proj}
            label={proj}
            icon={Ic.Folder}
            collapsible={{ defaultIsCollapsed: false }}
            endContent={
              <IconButton
                label="在此项目下新对话"
                icon={<Ic.Plus />}
                variant="ghost"
                size="sm"
                isDisabled={running}
                onClick={() => onNew(proj)}
              />
            }
          >
            {(projects[proj] ?? []).filter((id) => titleOf[id]).map(conv)}
          </SideNavItem>
        ))}
        {loose.length > 0 && (
          <SideNavItem label="默认" icon={Ic.Folder} collapsible={{ defaultIsCollapsed: false }}>
            {loose.map((s) => conv(s.session_id))}
          </SideNavItem>
        )}
      </SideNavSection>
    </SideNav>
  );
}
