import { HttpAgent } from "@ag-ui/client";
import { CopilotKit } from "@copilotkit/react-core";
import { CopilotChat } from "@copilotkit/react-ui";
import "@copilotkit/react-ui/styles.css";

// 本地单机：引擎 sidecar 暴露 AG-UI 协议端点（SSE）。CopilotKit 直连「自管 agent」，
// 无需 CopilotKit Node runtime（故不用 runtimeUrl，那是连 CopilotKit 自家 runtime 的）。
const agenticStudio = new HttpAgent({ url: "http://127.0.0.1:8765/agui" });

export default function App() {
  return (
    <CopilotKit agents__unsafe_dev_only={{ default: agenticStudio }}>
      <div className="studio">
        <aside className="panel left">
          <div className="brand">Agentic Studio</div>
          <h3>会话 / 资源</h3>
          <p className="dim">
            面板 phase 2：订阅 STATE_SNAPSHOT 显示已挂资源（DB / 文件夹 / shapefile），支持热加载/卸载。
          </p>
        </aside>

        <main className="panel center">
          <CopilotChat className="chat" />
        </main>

        <aside className="panel right">
          <h3>工作区产物</h3>
          <p className="dim">面板 phase 2：文件树 + 产物预览（简报 / 图表 / 几何图层）。</p>
        </aside>
      </div>
    </CopilotKit>
  );
}
