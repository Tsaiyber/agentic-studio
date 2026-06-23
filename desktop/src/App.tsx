import { HttpAgent } from "@ag-ui/client";
import { CopilotChat, CopilotKitProvider } from "@copilotkit/react-core/v2";
import "@copilotkit/react-core/v2/styles.css";

import { LeftPanel } from "./LeftPanel";
import { RightPanel } from "./RightPanel";

// 本地单机：引擎 sidecar 暴露 AG-UI 协议端点（SSE）。v2 Provider + 自管 HttpAgent 直连 /agui，
// 不用 runtimeUrl（那是 v1 连 CopilotKit 自家 runtime 的；与自管 agent 不通 → 之前的 runtime error）。
// agentId 显式绑定到注册键，避免"默认 agent 选不中"导致无输出。
const AGENT_ID = "agenticStudio";
// 固定 session id：聊天(threadId) 与右面板(workspace 文件) 共用同一会话 → 文件树即该会话产物。
const SESSION_ID = "studio";
const agenticStudio = new HttpAgent({ url: "http://127.0.0.1:8765/agui" });

export default function App() {
  return (
    <CopilotKitProvider agents__unsafe_dev_only={{ [AGENT_ID]: agenticStudio }}>
      <div className="studio">
        <LeftPanel sessionId={SESSION_ID} />

        <main className="panel center">
          <CopilotChat agentId={AGENT_ID} threadId={SESSION_ID} />
        </main>

        <RightPanel sessionId={SESSION_ID} />
      </div>
    </CopilotKitProvider>
  );
}
