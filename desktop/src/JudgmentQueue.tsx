import { useCallback, useEffect, useState } from "react";

const ENGINE = "http://127.0.0.1:8765";

interface Item {
  id: string;
  type: string;
  ref?: string;
  detail?: string;
  suggested_action?: string;
  leverage?: number;
  status?: string;
}

// 类型 → 中文标签（与后端 LEVERAGE 键对齐）。
const LABEL: Record<string, string> = {
  contradiction: "矛盾",
  direction: "方向",
  ungrounded_number: "未核验数字",
  unverified: "未核实",
  dangling_cite: "悬空引用",
  gap: "缺口",
  format: "格式",
};

const tier = (lev = 1): "hi" | "mid" | "lo" => (lev >= 5 ? "hi" : lev >= 4 ? "mid" : "lo");

// 飞行员驾舱：把 grounded-write 产出的 judgment_queue.json 呈现成可读的待办列表（只读视图）。
// 含 PCN 未核验数字(ungrounded_number)。无文件 / 无待办时自隐藏。
export function JudgmentQueue({ sessionId }: { sessionId: string }) {
  const [items, setItems] = useState<Item[] | null>(null);

  const [busy, setBusy] = useState("");

  const load = useCallback(() => {
    fetch(`${ENGINE}/sessions/${sessionId}/files?path=judgment_queue.json`)
      .then((r) => r.json())
      .then((d) => {
        if (d.type === "text") {
          try {
            setItems(JSON.parse(d.text).items ?? []);
            return;
          } catch {
            /* 损坏的 json → 当无 */
          }
        }
        setItems([]);
      })
      .catch(() => setItems([]));
  }, [sessionId]);
  useEffect(load, [load]);

  // 人裁决落盘：确定性写 judgment_queue.json（不触发 agent），处置后刷新列表。
  const resolve = (id: string, status: "resolved" | "dismissed") => {
    setBusy(id);
    fetch(`${ENGINE}/sessions/${sessionId}/judgments/${encodeURIComponent(id)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status }),
    })
      .then(() => load())
      .catch(() => {})
      .finally(() => setBusy(""));
  };

  const open = (items ?? []).filter((i) => (i.status ?? "open") === "open");
  if (!open.length) return null; // 无待办 → 不占位

  return (
    <details className="jq" open>
      <summary className="jq-head">
        判断队列
        <span className="jq-count">{open.length}</span>
        <button
          className="mini"
          title="刷新"
          onClick={(e) => {
            e.preventDefault();
            load();
          }}
        >
          ⟳
        </button>
      </summary>
      <div className="jq-list">
        {open.map((it) => (
          <div className={`jq-item ${tier(it.leverage)}`} key={it.id}>
            <div className="jq-item-h">
              <span className="jq-type">{LABEL[it.type] ?? it.type}</span>
              {it.ref && <span className="jq-ref">{it.ref}</span>}
            </div>
            {it.detail && <div className="jq-detail">{it.detail}</div>}
            {it.suggested_action && <div className="jq-action">→ {it.suggested_action}</div>}
            <div className="jq-item-actions">
              <button
                className="mini"
                disabled={busy === it.id}
                title="已处理（记为 resolved）"
                onClick={() => resolve(it.id, "resolved")}
              >
                ✓ 处理
              </button>
              <button
                className="mini"
                disabled={busy === it.id}
                title="忽略（记为 dismissed）"
                onClick={() => resolve(it.id, "dismissed")}
              >
                ✕ 忽略
              </button>
            </div>
          </div>
        ))}
      </div>
    </details>
  );
}
