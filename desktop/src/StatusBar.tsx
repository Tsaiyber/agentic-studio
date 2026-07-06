// 底部状态栏（参考 Codex / Claude Code desktop）：运行态 · 模型 · 上回合 tokens · 本会话累计成本。
// 用量来自引擎 usage 事件（/agui CustomEvent），接后端观测/成本闭环。

export interface Usage {
  model?: string;
  input: number;
  output: number;
  cost: number | null;
}

export function StatusBar({
  running,
  usage,
  sessionCost,
  onModelClick,
}: {
  running: boolean;
  usage: Usage | null;
  sessionCost: number;
  onModelClick?: () => void;
}) {
  return (
    <footer className="statusbar">
      <span className={`sb-dot ${running ? "on" : ""}`} />
      <span className="sb-item">{running ? "运行中" : "就绪"}</span>
      <span className="sb-sep">·</span>
      <button className="sb-item sb-model" title="点击切换模型" onClick={onModelClick}>
        {usage?.model ?? "选择模型"}
      </button>
      <span className="sb-spacer" />
      {usage && (
        <span className="sb-item" title="上一回合 tokens（输入 / 输出）">
          ↑{usage.input.toLocaleString()} ↓{usage.output.toLocaleString()}
        </span>
      )}
      <span className="sb-sep">·</span>
      <span className="sb-item sb-cost" title="本会话累计估算成本（$，按模型定价近似）">
        ≈${sessionCost.toFixed(4)}
      </span>
    </footer>
  );
}
