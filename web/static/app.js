// Minimal SSE client that appends tokens to message panes
(() => {
  const rooms = ["pm", "dev"]; // match server rendering
  rooms.forEach((room) => {
    const target = document.getElementById(`msgs-${room}`);
    if (!target) return;
    const es = new EventSource(`/events/${room}`);
    es.onmessage = (ev) => {
      try {
        const data = JSON.parse(ev.data);
        if (data.type === "token") {
          appendAgentBubble(target, room, data.text);
        } else if (data.type === "error") {
          appendAgentBubble(target, room, `Error: ${data.text || data.message}`, true);
        }
      } catch {
        // ignore
      }
    };
  });

  function appendAgentBubble(container, room, text, isError) {
    const div = document.createElement("div");
    div.className = `msg ${room === "dev" ? "from-dev" : "from-pm"}`;
    if (isError) div.style.borderColor = "var(--color-error)";
    div.innerHTML = `${escapeHtml(text)}<div class=timestamp>${room} • now</div>`;
    container.appendChild(div);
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
