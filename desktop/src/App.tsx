import { HttpAgent } from "@ag-ui/client";
import { CopilotChat, CopilotKitProvider } from "@copilotkit/react-core/v2";
import "@copilotkit/react-core/v2/styles.css";

// 本地单机：引擎 sidecar 暴露 AG-UI 协议端点（SSE）。v2 Provider + 自管 HttpAgent 直连 /agui，
// 不用 runtimeUrl（那是 v1 连 CopilotKit 自家 runtime 的；与自管 agent 不通 → 之前的 runtime error）。
// agentId 显式绑定到注册键，避免"默认 agent 选不中"导致无输出。
const AGENT_ID = "agenticStudio";
const agenticStudio = new HttpAgent({ url: "http://127.0.0.1:8765/agui" });

export default function App() {
  return (
    <CopilotKitProvider agents__unsafe_dev_only={{ [AGENT_ID]: agenticStudio }}>
      <div className="studio">
        <aside className="panel left">
          <div className="brand">Agentic Studio</div>
          <h3>会话 / 资源</h3>
          <p className="dim">
            面板 phase 2：订阅 STATE_SNAPSHOT 显示已挂资源（DB / 文件夹 / shapefile），支持热加载/卸载。
          </p>
        </aside>

        <main className="panel center">
          <CopilotChat agentId={AGENT_ID} />
        </main>

        <aside className="panel right">
          <h3>工作区产物</h3>
          <p className="dim">面板 phase 2：文件树 + 产物预览（简报 / 图表 / 几何图层）。</p>
        </aside>
      </div>
    </CopilotKitProvider>
  );
}
