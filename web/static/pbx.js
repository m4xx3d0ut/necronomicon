function refreshPbxPanels() {
  if (!window.htmx) return;
  const targets = [
    ["#agents-list", "/ui/agents"],
    ["#campaigns-panel", "/ui/campaigns"],
    ["#forks-panel", "/ui/forks"],
    ["#queue-panel", "/ui/queue"],
    ["#pbx-health-panel", "/ui/health"],
  ];
  targets.forEach(([selector, url]) => {
    const el = document.querySelector(selector);
    if (el) htmx.ajax("GET", url, { target: el, swap: "innerHTML" });
  });
}

function setupPbxEvents() {
  if (!window.EventSource) return;
  let source;
  try {
    source = new EventSource("/events/pbx");
  } catch {
    return;
  }
  source.onmessage = (event) => {
    try {
      const payload = JSON.parse(event.data || "{}");
      if (payload.type === "snapshot") refreshPbxPanels();
    } catch {}
  };
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", setupPbxEvents);
} else {
  setupPbxEvents();
}
