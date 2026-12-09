// Front-end for the control room: polls JSON state and renders stages, gates and chats.

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const STATUS_LABEL = {
  idle: "idle", running: "agents working", awaiting_gate: "waiting for your decision", done: "ready",
  cancelled: "cancelled", error: "needs attention", pending: "pending", approved: "approved",
};

async function api(url, body) {
  const res = await fetch(url, body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  if (!res.ok) {
    let msg = res.statusText;
    try { msg = (await res.json()).detail || msg; } catch (_) {}
    throw new Error(msg);
  }
  return res.json();
}

// --------------------------------------------------------------------------
// Project page
// --------------------------------------------------------------------------
function initProject(id) {
  let state = null;
  let selected = null;     // stage key being viewed
  let editing = null;      // "stage/agent" while an output is being edited
  let lastRender = "";
  let gateKey = "";

  const $ = (sel) => document.querySelector(sel);

  async function refresh() {
    try {
      state = await api(`/api/projects/${id}`);
    } catch (e) { return; }
    if (!selected) selected = (state.stages[state.stage_index] || state.stages[state.stages.length - 1]).key;
    const snapshot = JSON.stringify([state, selected]);
    if (snapshot !== lastRender && !editing) { lastRender = snapshot; render(); }
    const delay = state.status === "running" ? 2500 : 8000;
    setTimeout(refresh, delay);
  }

  function render() {
    $("#status").className = `badge ${state.status}`;
    $("#status").textContent = STATUS_LABEL[state.status] || state.status;
    $("#cost").textContent = `total cost $${(state.total_cost_usd || 0).toFixed(2)}`;

    $("#timeline").innerHTML = state.stages.map((s) => `
      <button class="tl-item ${s.key === selected ? "active" : ""} st-${s.status}" data-key="${s.key}">
        <span class="tl-dot"></span>
        <span><strong>${esc(s.title)}</strong><br>
        <small>${esc(STATUS_LABEL[s.status] || s.status)}${s.attempt > 1 ? ` · v${s.attempt}` : ""}</small></span>
      </button>`).join("");
    document.querySelectorAll(".tl-item").forEach((b) => b.onclick = () => { selected = b.dataset.key; lastRender = ""; render(); });

    const stage = state.stages.find((s) => s.key === selected);
    const outputs = stage.outputs.map((o) => renderOutput(stage, o)).join("");
    const gateHtml = renderGate(stage);
    $("#stage-view").innerHTML = `
      <div class="card">
        <h2>${esc(stage.title)}</h2>
        <div class="gate-q">⛩ Gate: ${esc(stage.gate_question)}</div>
      </div>
      <div id="gate-slot"></div>
      ${outputs || `<div class="card muted">This stage hasn't started yet.</div>`}`;

    // Keep the gate form (and what you typed) unless the stage/state changed.
    const newGateKey = `${stage.key}|${state.status}|${stage.status}|${stage.attempt}`;
    const slot = $("#gate-slot");
    if (gateKey === newGateKey && window._gateNode) slot.replaceWith(window._gateNode);
    else { slot.outerHTML = `<div id="gate-slot">${gateHtml}</div>`; window._gateNode = $("#gate-slot"); bindGate(stage); }
    gateKey = newGateKey;
    window._gateNode = $("#gate-slot");

    document.querySelectorAll("[data-edit]").forEach((b) => b.onclick = () => startEdit(b.dataset.edit));
    $("#decisions").innerHTML = state.decisions.slice().reverse().map((d) =>
      `<li><span class="badge ${d.action}">${esc(d.action)}</span> <strong>${esc(d.stage_title)}</strong>
       ${d.notes ? "— " + esc(d.notes) : ""} <span class="muted">${esc(d.at.replace("T", " ").slice(0, 16))}</span></li>`).join("")
      || `<li class="muted">No decisions yet.</li>`;
  }

  function renderOutput(stage, o) {
    const running = o.status === "running";
    const logs = o.log.length ? `<details class="log" ${running ? "open" : ""}><summary>Activity (${o.log.length})</summary>
      <ul>${o.log.slice().reverse().map((l) => `<li class="${l.kind}">${l.kind === "tool" ? "🔧" : "💬"} ${esc(l.text)}</li>`).join("")}</ul></details>` : "";
    return `
      <article class="card output st-${o.status}">
        <header class="out-head">
          <h3>${esc(o.title)}</h3>
          <div>
            <span class="badge ${o.status}">${running ? '<span class="spinner"></span> working' : esc(o.status)}</span>
            ${o.edited ? '<span class="badge">edited by you</span>' : ""}
            ${o.cost_usd ? `<span class="muted small">$${o.cost_usd.toFixed(2)}</span>` : ""}
            ${o.status === "done" && stage.status === "awaiting_gate" ? `<button class="btn small" data-edit="${stage.key}/${o.agent}">Edit</button>` : ""}
          </div>
        </header>
        ${o.error ? `<div class="notice err">${esc(o.error)}</div>` : ""}
        ${logs}
        <div class="md" id="out-${o.agent}">${o.html || (running ? '<p class="muted">The expert is working… activity appears above.</p>' : "")}</div>
      </article>`;
  }

  function renderGate(stage) {
    if (!stage.current) {
      return stage.status === "approved" ? `<div class="card gate-done">✅ Approved</div>` : "";
    }
    if (state.status === "running") return `<div class="card gate-wait"><span class="spinner"></span> Agents are working. The gate opens when they're done.</div>`;
    if (state.status === "cancelled") return `<div class="card gate-done">✖ Project cancelled.</div>`;
    if (state.status === "done") return `<div class="card gate-done">🎉 All gates passed — the event is ready to run.</div>`;
    const agentsChecks = stage.outputs.map((o) =>
      `<label class="check"><input type="checkbox" name="agents" value="${o.agent}" checked> ${esc(o.title)}</label>`).join("");
    const isError = state.status === "error";
    return `
      <div class="card gate">
        <h3>${isError ? "⚠️ Some experts failed" : "Your decision"}</h3>
        <textarea id="gate-notes" rows="3" placeholder="Decisions & notes for the next experts (e.g. 'Go with name #2, price 12€, venue: option 1')  — or what to change"></textarea>
        <div class="row small">Revise: ${agentsChecks}</div>
        <div class="row">
          ${isError ? `<button class="btn primary" data-act="retry">Retry failed</button>` : `<button class="btn primary" data-act="approve">✓ Approve &amp; continue</button>`}
          <button class="btn" data-act="revise">↻ Request changes</button>
          <button class="btn danger" data-act="reject">✖ Reject project</button>
        </div>
        <div id="gate-msg" class="small"></div>
      </div>`;
  }

  function bindGate(stage) {
    document.querySelectorAll("[data-act]").forEach((b) => b.onclick = async () => {
      const action = b.dataset.act;
      const notes = ($("#gate-notes") || {}).value || "";
      const agents = [...document.querySelectorAll("input[name=agents]:checked")].map((c) => c.value);
      if (action === "revise" && !notes.trim()) { $("#gate-msg").textContent = "Write what should change."; return; }
      if (action === "reject" && !confirm("Reject and cancel this project?")) return;
      b.disabled = true;
      try {
        if (action === "retry") await api(`/api/projects/${id}/retry`, {});
        else await api(`/api/projects/${id}/decision`, { action, notes, agents });
        if (action === "approve") selected = null;
        gateKey = ""; lastRender = "";
        setTimeout(refresh, 300);
      } catch (e) { $("#gate-msg").textContent = e.message; b.disabled = false; }
    });
  }

  function startEdit(key) {
    const [stageKey, agent] = key.split("/");
    const o = state.stages.find((s) => s.key === stageKey).outputs.find((x) => x.agent === agent);
    editing = key;
    const box = document.getElementById(`out-${agent}`);
    box.innerHTML = `<textarea class="mono" rows="24">${esc(o.output)}</textarea>
      <div class="row"><button class="btn primary">Save</button><button class="btn ghost">Cancel</button></div>`;
    const [save, cancel] = box.querySelectorAll("button");
    cancel.onclick = () => { editing = null; lastRender = ""; render(); };
    save.onclick = async () => {
      await api(`/api/projects/${id}/outputs/${stageKey}/${agent}`, { text: box.querySelector("textarea").value });
      editing = null; lastRender = ""; refresh();
    };
  }

  refresh();
}

// --------------------------------------------------------------------------
// Chat page
// --------------------------------------------------------------------------
function initChat(id) {
  const box = document.getElementById("messages");
  const input = document.getElementById("chat-input");
  const send = document.getElementById("chat-send");
  let last = "";

  async function refresh() {
    let chat;
    try { chat = await api(`/api/chats/${id}`); } catch (e) { return; }
    const snap = JSON.stringify(chat);
    if (snap !== last) {
      last = snap;
      box.innerHTML = chat.messages.map((m) => {
        if (m.role === "user") return `<div class="msg user">${esc(m.text)}</div>`;
        const working = !m.text && chat.status === "running";
        const logs = (m.log || []).length ? `<details class="log" ${working ? "open" : ""}><summary>Activity (${m.log.length})</summary><ul>${m.log.slice().reverse().map((l) => `<li>${l.kind === "tool" ? "🔧" : "💬"} ${esc(l.text)}</li>`).join("")}</ul></details>` : "";
        return `<div class="msg agent">${logs}${working ? '<p class="muted"><span class="spinner"></span> thinking…</p>' : `<div class="md">${m.html}</div>`}</div>`;
      }).join("") || `<p class="muted">Start the conversation below.</p>`;
      document.getElementById("chat-cost").textContent = chat.total_cost_usd ? `· cost $${chat.total_cost_usd.toFixed(2)}` : "";
      send.disabled = chat.status === "running";
      window.scrollTo(0, document.body.scrollHeight);
    }
    setTimeout(refresh, chat.status === "running" ? 2000 : 6000);
  }

  document.getElementById("chat-form").onsubmit = async (e) => {
    e.preventDefault();
    const text = input.value.trim();
    if (!text) return;
    send.disabled = true;
    try { await api(`/api/chats/${id}/messages`, { text }); input.value = ""; }
    catch (err) { alert(err.message); }
    last = ""; refresh();
  };
  input.addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) document.getElementById("chat-form").requestSubmit(); });
  refresh();
}
