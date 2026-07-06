import { useEffect, useState } from "react";

// 会话观测概览（参考 Codex/Claude Code 会话统计）：回合 · 工具 · 错误率 · tokens · 成本。
// 消费后端 /digest（读 trajectory.jsonl）。无轨迹 → 不占位。
const ENGINE = "http://127.0.0.1:8765";

interface Digest {
  steps: number;
  turns: number;
  tool_calls: number;
  tool_errors: number;
  error_rate: number;
  input_tokens: number;
  output_tokens: number;
  cost: number;
  tool_freq: Record<string, number>;
}

export function SessionStats({ sessionId, reloadKey }: { sessionId: string; reloadKey?: number }) {
  const [d, setD] = useState<Digest | null>(null);
  useEffect(() => {
    fetch(`${ENGINE}/sessions/${sessionId}/digest`)
      .then((r) => r.json())
      .then((x: Digest) => setD(x))
      .catch(() => setD(null));
  }, [sessionId, reloadKey]);

  if (!d || d.turns === 0) return null; // 该会话还没轨迹 → 不显示
  const topTool = Object.keys(d.tool_freq ?? {})[0];
  const tok = d.input_tokens + d.output_tokens;
  return (
    <div className="sess-stats" title="本会话观测（消费 trajectory）">
      <span className="ss-item">{d.turns} 回合</span>
      <span className="ss-sep">·</span>
      <span className="ss-item">{d.tool_calls} 工具</span>
      {d.tool_errors > 0 && (
        <span className="ss-item ss-err" title={`${d.tool_errors} 次工具出错`}>
          {(d.error_rate * 100).toFixed(0)}% 错
        </span>
      )}
      {tok > 0 && (
        <>
          <span className="ss-sep">·</span>
          <span className="ss-item">{tok.toLocaleString()} tok</span>
        </>
      )}
      {d.cost > 0 && <span className="ss-item ss-cost">≈${d.cost.toFixed(4)}</span>}
      {topTool && (
        <span className="ss-top" title="最常用工具">
          常用 {topTool}
        </span>
      )}
    </div>
  );
}
