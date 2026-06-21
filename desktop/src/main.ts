// Agentic Studio 前端（P1）：会话 / 对话流 / workspace 产物 / 模型 / 能力。
// 经本地 REST + WebSocket 调引擎（agentic_studio/server/app.py）。纯浏览器 API，
// 不耦合 Tauri —— 在 Tauri webview 与普通浏览器(vite dev)里都能跑。

const ENGINE = "http://127.0.0.1:8765";
const WS_BASE = "ws://127.0.0.1:8765";
const MODELS = [
  "deepseek:deepseek-chat",
  "anthropic:claude-opus-4-8",
  "anthropic:claude-sonnet-4-6",
  "openai:gpt-4o",
];
const IMG = [".png", ".jpg", ".jpeg", ".gif", ".webp"];

type SessionMeta = { session_id: string; title?: string; created?: string };
type FileEntry = { name: string; dir: boolean; size: number | null };

function el<T extends HTMLElement>(id: string): T {
  const e = document.getElementById(id);
  if (!e) throw new Error(`missing #${id}`);
  return e as T;
}

async function api(path: string, init?: RequestInit): Promise<any> {
  const r = await fetch(ENGINE + path, init);
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  return r.json();
}

const jsonPost = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

// ---------------- state ----------------
let activeSid: string | null = null;
let ws: WebSocket | null = null;
let wsSid: string | null = null;
const selectedCaps = new Set<string>();
let curAssistant: HTMLElement | null = null;
let curTools: HTMLElement | null = null;

// ---------------- engine status ----------------
async function pollHealth(): Promise<void> {
  const s = el("engine-status");
  try {
    const h = await api("/health");
    s.textContent = `引擎 v${h.version} 已连接`;
    s.className = "status ok";
  } catch {
    s.textContent = "引擎未连接（运行 agentic-studio serve）";
    s.className = "status err";
  }
}

// ---------------- capabilities + models ----------------
async function loadCapabilities(): Promise<void> {
  const data = await api("/capabilities");
  const caps: string[] = data.capabilities ?? [];
  const plugins: string[] = data.plugins ?? [];
  caps.forEach((c) => selectedCaps.add(c)); // 默认全挂
  el<HTMLSelectElement>("model-select").innerHTML = MODELS.map(
    (m) => `<option value="${m}">${m}</option>`,
  ).join("");
  const capsEl = el("caps");
  capsEl.title = "挂载能力 | plugin: " + (plugins.join(", ") || "（无）");
  capsEl.innerHTML = caps
    .map((c) => `<label><input type="checkbox" data-cap="${c}" checked> ${c}</label>`)
    .join("");
  capsEl.querySelectorAll("input").forEach((inp) => {
    inp.addEventListener("change", () => {
      const node = inp as HTMLInputElement;
      const c = node.dataset.cap as string;
      if (node.checked) selectedCaps.add(c);
      else selectedCaps.delete(c);
    });
  });
}

// ---------------- sessions ----------------
async function loadSessions(): Promise<void> {
  const data = await api("/sessions");
  const rows: SessionMeta[] = data.sessions ?? [];
  const list = el("session-list");
  list.innerHTML = "";
  for (const s of rows) {
    const li = document.createElement("li");
    if (s.session_id === activeSid) li.className = "active";
    li.innerHTML =
      `<span class="title">${s.title || s.session_id}<br>` +
      `<span class="sid">${s.session_id}</span></span>` +
      `<button class="del" title="删除">✕</button>`;
    li.querySelector(".title")!.addEventListener("click", () =>
      selectSession(s.session_id, s.title || s.session_id),
    );
    li.querySelector(".del")!.addEventListener("click", async (e) => {
      e.stopPropagation();
      if (!confirm(`删除会话 ${s.session_id}？（含产物，不可逆）`)) return;
      await api(`/sessions/${s.session_id}`, { method: "DELETE" });
      if (activeSid === s.session_id) {
        activeSid = null;
        el("active-title").textContent = "（未选会话）";
        el("messages").innerHTML = "";
        el("file-tree").innerHTML = "";
        el("viewer").innerHTML = "";
      }
      loadSessions();
    });
    list.appendChild(li);
  }
}

async function newSession(): Promise<void> {
  const sid = prompt("会话 id（字母/数字/-/_）：", "s-" + Date.now().toString(36));
  if (!sid) return;
  const title = prompt("标题（可空）：", "") ?? "";
  await api("/sessions", jsonPost({ session_id: sid, title }));
  await loadSessions();
  selectSession(sid, title || sid);
}

async function selectSession(sid: string, title: string): Promise<void> {
  activeSid = sid;
  el("active-title").textContent = title;
  curAssistant = null;
  curTools = null;
  await loadSessions(); // 刷新高亮
  const msgs = el("messages");
  msgs.innerHTML = "";
  try {
    const h = await api(`/sessions/${sid}/history`);
    for (const m of (h.history ?? []) as { role: string; content: string }[]) {
      addMessage(m.role, m.content);
    }
  } catch {
    /* 新会话无历史 */
  }
  loadFiles("");
}

// ---------------- chat ----------------
function addMessage(role: string, text: string): HTMLElement {
  const div = document.createElement("div");
  div.className = `msg ${role}`;
  div.textContent = text;
  const msgs = el("messages");
  msgs.appendChild(div);
  msgs.scrollTop = msgs.scrollHeight;
  return div;
}

function ensureWs(sid: string): Promise<WebSocket> {
  if (ws && wsSid === sid && ws.readyState === WebSocket.OPEN) return Promise.resolve(ws);
  if (ws) {
    try {
      ws.close();
    } catch {
      /* ignore */
    }
    ws = null;
  }
  return new Promise((resolve, reject) => {
    const sock = new WebSocket(`${WS_BASE}/sessions/${sid}/chat`);
    sock.onopen = () => {
      ws = sock;
      wsSid = sid;
      resolve(sock);
    };
    sock.onerror = () => reject(new Error("WS 连接失败（引擎未启动？）"));
    sock.onmessage = (ev) => handleEvent(JSON.parse(ev.data));
    sock.onclose = () => {
      if (ws === sock) ws = null;
    };
  });
}

function handleEvent(ev: any): void {
  switch (ev.type) {
    case "text_delta":
      if (!curAssistant) curAssistant = addMessage("assistant", "");
      curAssistant.textContent += ev.text;
      el("messages").scrollTop = el("messages").scrollHeight;
      break;
    case "tool_start":
    case "tool_end": {
      if (!curTools) {
        curTools = document.createElement("div");
        curTools.className = "tools";
        el("messages").appendChild(curTools);
      }
      const chip = document.createElement("span");
      chip.className = "tool" + (ev.is_error ? " err" : "");
      chip.textContent = (ev.type === "tool_start" ? "▶ " : "✓ ") + ev.tool_name;
      curTools.appendChild(chip);
      break;
    }
    case "permission_request":
      renderPermission(ev.data ?? {});
      break;
    case "error":
      addMessage("error", ev.text);
      finishTurn();
      break;
    case "agent_end":
      finishTurn();
      loadFiles(""); // 回合结束，产物可能更新
      break;
  }
}

function renderPermission(data: any): void {
  const wrap = document.createElement("div");
  wrap.className = "msg perm";
  wrap.innerHTML =
    `<div>⚠️ 请求执行工具 <b>${data.tool_name ?? "?"}</b></div>` +
    `<pre class="perm-args">${JSON.stringify(data.args ?? {})}</pre>` +
    `<div class="perm-btns"><button class="ok">批准</button><button class="no">拒绝</button></div>`;
  const decide = (approve: boolean) => {
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ type: "permission_decision", id: data.id, approve }));
    }
    const btns = wrap.querySelector(".perm-btns")!;
    btns.textContent = approve ? "✓ 已批准" : "✕ 已拒绝";
  };
  wrap.querySelector(".ok")!.addEventListener("click", () => decide(true));
  wrap.querySelector(".no")!.addEventListener("click", () => decide(false));
  el("messages").appendChild(wrap);
  el("messages").scrollTop = el("messages").scrollHeight;
}

function finishTurn(): void {
  curAssistant = null;
  curTools = null;
  el<HTMLButtonElement>("send").disabled = false;
}

async function send(): Promise<void> {
  const input = el<HTMLTextAreaElement>("input");
  const text = input.value.trim();
  if (!text) return;
  if (!activeSid) {
    addMessage("error", "请先新建/选择一个会话");
    return;
  }
  addMessage("user", text);
  input.value = "";
  curAssistant = null;
  curTools = null;
  el<HTMLButtonElement>("send").disabled = true;
  try {
    const sock = await ensureWs(activeSid);
    const gateOn = el<HTMLInputElement>("gate-toggle").checked;
    sock.send(
      JSON.stringify({
        text,
        model: el<HTMLSelectElement>("model-select").value,
        capabilities: Array.from(selectedCaps),
        gated_tools: gateOn ? ["*"] : [],
      }),
    );
  } catch (e: any) {
    addMessage("error", String(e?.message ?? e));
    finishTurn();
  }
}

// ---------------- @files ----------------
async function attachFile(f: File): Promise<void> {
  if (!activeSid) {
    addMessage("error", "请先选择会话再附加文件");
    return;
  }
  const fd = new FormData();
  fd.append("file", f);
  try {
    const r = await fetch(`${ENGINE}/sessions/${activeSid}/attach`, { method: "POST", body: fd });
    if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
    const data = await r.json();
    const input = el<HTMLTextAreaElement>("input");
    const hint = `（附件：${data.path}，请先 read_file 阅读）`;
    input.value = input.value ? `${input.value}\n${hint}` : hint;
    input.focus();
    loadFiles(""); // 刷新树，显示 attachments/
  } catch (e: any) {
    addMessage("error", "上传失败：" + String(e?.message ?? e));
  }
}

// ---------------- workspace ----------------
async function loadFiles(path: string): Promise<void> {
  if (!activeSid) return;
  const tree = el("file-tree");
  try {
    const data = await api(`/sessions/${activeSid}/files?path=${encodeURIComponent(path)}`);
    tree.innerHTML = "";
    if (path) {
      const up = document.createElement("li");
      up.className = "dir";
      up.textContent = "📁 .. 上级";
      const parent = path.split("/").slice(0, -1).join("/");
      up.addEventListener("click", () => loadFiles(parent));
      tree.appendChild(up);
    }
    for (const f of (data.entries ?? []) as FileEntry[]) {
      const li = document.createElement("li");
      li.className = f.dir ? "dir" : "";
      li.textContent = (f.dir ? "📁 " : "📄 ") + f.name;
      const full = path ? `${path}/${f.name}` : f.name;
      li.addEventListener("click", () => (f.dir ? loadFiles(full) : viewFile(full)));
      tree.appendChild(li);
    }
    if (!tree.children.length) tree.innerHTML = `<li class="empty">（空）</li>`;
  } catch {
    tree.innerHTML = `<li class="empty">（无产物）</li>`;
  }
}

async function viewFile(path: string): Promise<void> {
  const v = el("viewer");
  try {
    const data = await api(`/sessions/${activeSid}/files?path=${encodeURIComponent(path)}`);
    if (data.type === "text") {
      const pre = document.createElement("pre");
      pre.textContent = data.text;
      v.innerHTML = "";
      v.appendChild(pre);
    } else if (data.type === "binary" && IMG.includes(data.suffix)) {
      const url = `${ENGINE}/sessions/${activeSid}/raw?path=${encodeURIComponent(path)}`;
      v.innerHTML = `<img src="${url}" alt="${path}" />`;
    } else {
      v.innerHTML = `<div class="empty">二进制 ${data.suffix ?? ""}（${data.size ?? "?"} B）</div>`;
    }
  } catch (e: any) {
    v.innerHTML = `<div class="empty">${String(e?.message ?? e)}</div>`;
  }
}

// ---------------- init ----------------
window.addEventListener("DOMContentLoaded", async () => {
  el("new-session").addEventListener("click", newSession);
  el("ws-refresh").addEventListener("click", () => loadFiles(""));
  const fileInput = el<HTMLInputElement>("file-input");
  el("attach").addEventListener("click", () => fileInput.click());
  fileInput.addEventListener("change", () => {
    const f = fileInput.files?.[0];
    if (f) attachFile(f);
    fileInput.value = "";
  });
  el("composer").addEventListener("submit", (e) => {
    e.preventDefault();
    send();
  });
  el<HTMLTextAreaElement>("input").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      send();
    }
  });
  await pollHealth();
  setInterval(pollHealth, 5000);
  try {
    await loadCapabilities();
  } catch {
    /* 引擎未起时静默 */
  }
  try {
    await loadSessions();
  } catch {
    /* ignore */
  }
});
