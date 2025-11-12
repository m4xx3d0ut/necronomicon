// Minimal SSE client that appends tokens to message panes
(() => {
  const rooms = ["pm", "dev"]; // match server rendering
  const current = new Map(); // room -> {el, text}
  rooms.forEach((room) => {
    const target = document.getElementById(`msgs-${room}`);
    if (!target) return;
    const es = new EventSource(`/events/${room}`);
    es.onmessage = (ev) => {
      try {
        const data = JSON.parse(ev.data);
        if (data.type === "token") {
          appendOrGrowBubble(target, room, data.text);
        } else if (data.type === "tool") {
          handleToolEvent(target, room, data);
          current.delete(room);
        } else if (data.type === "patch") {
          appendPatchBubble(target, room, data.text);
          current.delete(room);
        } else if (data.type === "error") {
          const msg = data.text || data.message || "Adapter error";
          appendOrGrowBubble(target, room, `Error: ${msg}`, true);
          showToast(msg, "error");
          current.delete(room);
        } else if (data.type === "done") {
          current.delete(room);
        }
      } catch {
        // ignore
      }
    };
  });

  function appendOrGrowBubble(container, room, text, isError) {
    const existing = current.get(room);
    if (!existing) {
      const div = document.createElement("div");
      div.className = `msg ${room === "dev" ? "from-dev" : "from-pm"}`;
      if (isError) div.style.borderColor = "var(--color-error)";
      div.innerHTML = `<span class=content></span><div class=timestamp>${room} • now</div>`;
      container.appendChild(div);
      current.set(room, { el: div, text: "" });
    }
    const entry = current.get(room);
    entry.text += text;
    entry.el.querySelector(".content").innerHTML = escapeHtml(entry.text);
    container.scrollTop = container.scrollHeight;
  }

  function escapeHtml(s) {
    return String(s)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#039;");
  }
})();

function appendPatchBubble(container, room, patchText) {
  const div = document.createElement("div");
  div.className = `msg ${room === "dev" ? "from-dev" : "from-pm"}`;
  const pre = document.createElement("div");
  pre.className = "diff";
  pre.append(...renderDiffLines(patchText));
  div.appendChild(pre);
  const ts = document.createElement("div");
  ts.className = "timestamp";
  ts.textContent = `${room} • patch`;
  div.appendChild(ts);
  container.appendChild(div);
  container.scrollTop = container.scrollHeight;
}

function renderDiffLines(text) {
  const lines = String(text).split(/\r?\n/);
  return lines.map((line) => {
    const el = document.createElement("div");
    el.className = "diff-line";
    if (line.startsWith("+++ ") || line.startsWith("--- ") || line.startsWith("diff --git")) {
      el.classList.add("diff-file");
    } else if (line.startsWith("@@")) {
      el.classList.add("diff-hunk");
    } else if (line.startsWith("+")) {
      if (!line.startsWith("+++")) el.classList.add("diff-add");
    } else if (line.startsWith("-")) {
      if (!line.startsWith("---")) el.classList.add("diff-del");
    } else if (line.startsWith("*** ")) {
      el.classList.add("diff-file");
    }
    el.textContent = line;
    return el;
  });
}

function appendToolBubble(container, room, evt) {
  const div = document.createElement("div");
  div.className = `msg ${room === "dev" ? "from-dev" : "from-pm"}`;
  const details = document.createElement("details");
  details.className = "tool";
  const summary = document.createElement("summary");
  summary.textContent = evt.text || `[tool] ${evt.name || ''}`;
  details.appendChild(summary);
  if (evt.stdout || evt.stderr) {
    const pre = document.createElement("pre");
    pre.className = "diff";
    pre.textContent = [evt.stdout, evt.stderr].filter(Boolean).join("\n");
    details.appendChild(pre);
  }
  div.appendChild(details);
  const ts = document.createElement("div");
  ts.className = "timestamp";
  ts.textContent = `${room} • tool`;
  div.appendChild(ts);
  container.appendChild(div);
  container.scrollTop = container.scrollHeight;
}

// Grouped tool sessions (start/end)
const __toolSessions = new Map(); // room -> Map(name -> session)
function handleToolEvent(container, room, evt) {
  if (!__toolSessions.has(room)) __toolSessions.set(room, new Map());
  const sessions = __toolSessions.get(room);
  const key = evt.name || "command";
  if (evt.phase === "start") {
    const div = document.createElement("div");
    div.className = `msg ${room === "dev" ? "from-dev" : "from-pm"}`;
    const details = document.createElement("details");
    details.className = "tool";
    details.open = true;
    const summary = document.createElement("summary");
    const status = document.createElement("span");
    status.className = "status";
    status.textContent = "(running)";
    summary.textContent = evt.text || `[tool:start] ${key}`;
    summary.appendChild(status);
    details.appendChild(summary);
    const pre = document.createElement("pre");
    pre.className = "diff";
    details.appendChild(pre);
    div.appendChild(details);
    const ts = document.createElement("div");
    ts.className = "timestamp";
    ts.textContent = `${room} • tool`;
    div.appendChild(ts);
    container.appendChild(div);
    container.scrollTop = container.scrollHeight;
    sessions.set(key, { div, details, pre, startedAt: Date.now(), summary });
  } else if (evt.phase === "end") {
    const s = sessions.get(key);
    if (s) {
      const ms = Math.max(0, Date.now() - s.startedAt);
      const status = s.summary.querySelector(".status");
      if (status) status.textContent = `(done in ${Math.round(ms / 100) / 10}s)`;
      sessions.delete(key);
    } else {
      // No start seen; render a one-off tool bubble
      appendToolBubble(container, room, evt);
    }
  } else {
    const s = sessions.get(key);
    if (s && evt.text) {
      s.pre.textContent += (s.pre.textContent ? "\n" : "") + evt.text;
      s.details.open = true;
      container.scrollTop = container.scrollHeight;
    } else {
      appendToolBubble(container, room, evt);
    }
  }
}

function showToast(text) {
  const t = document.createElement("div");
  t.className = "toast";
  t.textContent = text;
  document.body.appendChild(t);
  setTimeout(() => t.remove(), 3500);
}
