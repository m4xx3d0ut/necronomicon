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
          appendToolBubble(target, room, data);
          current.delete(room);
        } else if (data.type === "patch") {
          appendPatchBubble(target, room, data.text);
          current.delete(room);
        } else if (data.type === "error") {
          appendOrGrowBubble(target, room, `Error: ${data.text || data.message}`, true);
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
