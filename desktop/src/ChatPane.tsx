import { HttpAgent } from "@ag-ui/client";
import { CopilotChat, CopilotKitProvider } from "@copilotkit/react-core/v2";
import "@copilotkit/react-core/v2/styles.css";
import { useMemo, useState } from "react";

import { Resources } from "./Resources";
import { plotRenderer } from "./toolRenderers";

const AGENT_ID = "agenticStudio";
const ENGINE = "http://127.0.0.1:8765";

export function ChatPane({ sessionId }: { sessionId: string }) {
  // 自管 AG-UI agent，直连 /agui（无 Node runtime）。memo 一次，threadId 随会话切换。
  const agent = useMemo(() => new HttpAgent({ url: `${ENGINE}/agui` }), []);
  const [showRes, setShowRes] = useState(false);

  return (
    <CopilotKitProvider
      agents__unsafe_dev_only={{ [AGENT_ID]: agent }}
      renderToolCalls={[plotRenderer]}
    >
      <main className="panel center">
        <div className="chat-body">
          <CopilotChat agentId={AGENT_ID} threadId={sessionId} />
        </div>

        {/* 组织 workspace：悬浮在输入框左下角的「+」，弹出资源挂载面板 */}
        {showRes && (
          <div className="res-pop">
            <Resources sessionId={sessionId} />
          </div>
        )}
        <button
          className={`ws-fab ${showRes ? "on" : ""}`}
          onClick={() => setShowRes((s) => !s)}
          title="组织 workspace（挂载文件夹/DB/URL/git）"
        >
          ＋
        </button>
      </main>
    </CopilotKitProvider>
  );
}
