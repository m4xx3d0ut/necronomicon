function refreshPbxPanels() {
  if (!window.htmx) return;
  const targets = [
    ["#agents-list", "/ui/agents"],
    ["#campaigns-panel", "/ui/campaigns"],
    ["#forks-panel", "/ui/forks"],
    ["#queue-panel", "/ui/queue"],
    ["#pbx-health-panel", "/ui/health"],
    ["#delivery-audit-panel", "/ui/delivery-audit"],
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

function setupFirstRunOverlay() {
  const overlay = document.getElementById("first-run-overlay");
  const toggleBtn = document.getElementById("first-run-toggle");
  if (!overlay || !toggleBtn) return;

  const PREF_KEY = "necronomicon.pbxFirstRun.enabled";
  const SESSION_KEY = "necronomicon.pbxFirstRun.dismissed";

  const isEnabled = () => localStorage.getItem(PREF_KEY) !== "false";
  const setEnabled = (value) => localStorage.setItem(PREF_KEY, value ? "true" : "false");
  const isSessionDismissed = () => sessionStorage.getItem(SESSION_KEY) === "true";
  const snoozeSession = () => sessionStorage.setItem(SESSION_KEY, "true");
  const resetSessionSnooze = () => sessionStorage.removeItem(SESSION_KEY);

  const setVisible = (visible) => {
    overlay.classList.toggle("is-visible", visible);
    overlay.setAttribute("aria-hidden", visible ? "false" : "true");
    toggleBtn.setAttribute("aria-pressed", visible ? "true" : "false");
  };

  const showOverlay = (manual = false) => {
    if (manual) resetSessionSnooze();
    setVisible(true);
  };

  const hideOverlay = () => setVisible(false);

  overlay.addEventListener("click", (event) => {
    const btn = event.target.closest("[data-first-run-action]");
    if (!btn) return;
    const action = btn.getAttribute("data-first-run-action");
    if (action === "accept-disable") {
      setEnabled(false);
      snoozeSession();
      hideOverlay();
    } else if (action === "accept-keep") {
      setEnabled(true);
      snoozeSession();
      hideOverlay();
    }
  });

  toggleBtn.addEventListener("click", () => {
    if (overlay.classList.contains("is-visible")) return;
    showOverlay(true);
  });

  const clearSessionFlag = () => resetSessionSnooze();
  window.addEventListener("beforeunload", clearSessionFlag);
  window.addEventListener("pagehide", clearSessionFlag);

  if (isEnabled() && !isSessionDismissed()) {
    showOverlay();
  } else {
    hideOverlay();
  }
}

function setupPbxUi() {
  setupPbxEvents();
  setupFirstRunOverlay();
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", setupPbxUi);
} else {
  setupPbxUi();
}
