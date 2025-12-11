function scrollMessagesToBottom(container) {
  if (!container || typeof container.scrollHeight !== "number") return;
  requestAnimationFrame(() => {
    container.scrollTop = container.scrollHeight;
  });
}

function getSwapMode(elt) {
  if (!elt || typeof elt.getAttribute !== "function") return null;
  const raw = elt.getAttribute("hx-swap");
  if (!raw) return null;
  const mode = raw.trim().split(/\s+/)[0];
  return mode ? mode.toLowerCase() : null;
}

function collectMessageContainers(target) {
  const out = [];
  if (!target) return out;
  const isMessageList = (el) => Boolean(el && el.matches && el.matches('.messages[id^="msgs-"]'));
  if (isMessageList(target)) out.push(target);
  if (typeof target.querySelectorAll === "function") {
    target.querySelectorAll('.messages[id^="msgs-"]').forEach((node) => out.push(node));
  }
  if (typeof target.closest === "function") {
    const parent = target.closest('.messages[id^="msgs-"]');
    if (parent) out.push(parent);
  }
  return out.filter((el, idx) => out.indexOf(el) === idx);
}

function scrollAllMessageLists() {
  document.querySelectorAll('.messages[id^="msgs-"]').forEach(scrollMessagesToBottom);
}

(function setupAutoScrollOnSwap(){
  const attach = () => {
    document.body.addEventListener('htmx:afterSwap', (event) => {
      const detail = event.detail || {};
      const containers = collectMessageContainers(detail.target);
      if (!containers.length) return;
      const mode = getSwapMode(detail.elt) || 'innerHTML';
      if (mode === 'afterbegin') return;
      containers.forEach(scrollMessagesToBottom);
    });
  };
  const ready = () => {
    attach();
    scrollAllMessageLists();
  };
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', ready);
  } else {
    ready();
  }
})();

const FILES_BASE_STORAGE_KEY = 'necronomicon.files.base';

function getStoredFilesBase(){
  try {
    return localStorage.getItem(FILES_BASE_STORAGE_KEY) || '.';
  } catch {
    return '.';
  }
}

function setStoredFilesBase(value){
  const trimmed = (value || '').trim() || '.';
  window.currentFilesBase = trimmed;
  try {
    localStorage.setItem(FILES_BASE_STORAGE_KEY, trimmed);
  } catch {}
  document.dispatchEvent(new CustomEvent('files:base-change', { detail: trimmed }));
  return trimmed;
}

window.currentFilesBase = window.currentFilesBase || getStoredFilesBase();

const FILE_INDEX_TTL_MS = 60_000;
const __fileIndexCache = new Map();
const __fileIndexPending = new Map();
let __fileIndexErrorKey = null;
let __fileIndexMountErrorKey = null;
const __pmWsIndexCache = new Map(); // room -> payload
const __pmWsIndexPending = new Map(); // room -> promise
let __pmWsIndexErrorRoom = null;

function normalizeFilesBase(value) {
  const raw = (value || '.').trim();
  return raw || '.';
}

function buildFilesIndexKey(base, room) {
  return `${room || 'pm'}::${normalizeFilesBase(base)}`;
}

function getCachedFilesIndex(base, room) {
  const key = buildFilesIndexKey(base, room);
  const cached = __fileIndexCache.get(key);
  if (!cached) return null;
  if (FILE_INDEX_TTL_MS > 0 && (Date.now() - cached.fetchedAt) > FILE_INDEX_TTL_MS) {
    __fileIndexCache.delete(key);
    return null;
  }
  return cached;
}

function requestFilesIndex(base, room, options = {}) {
  const normalizedBase = normalizeFilesBase(base);
  const key = buildFilesIndexKey(normalizedBase, room);
  if (!options.force) {
    const cached = getCachedFilesIndex(normalizedBase, room);
    if (cached) return Promise.resolve(cached);
  }
  if (__fileIndexPending.has(key)) return __fileIndexPending.get(key);
  const params = new URLSearchParams({ base: normalizedBase, room: room || 'pm' });
  const pending = fetch(`/ui/files/index?${params.toString()}`)
    .then((resp) => {
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      return resp.json();
    })
    .then((data) => {
      const payload = {
        ...data,
        base: data.base || normalizedBase,
        room: data.room || room || 'pm',
        fetchedAt: Date.now(),
      };
      __fileIndexCache.set(key, payload);
      __fileIndexErrorKey = null;
      if (payload.mount_error && __fileIndexMountErrorKey !== key) {
        __fileIndexMountErrorKey = key;
        showToast('PM workspace could not access the selected repo. Files may need attachments.');
      }
      document.dispatchEvent(new CustomEvent('files:index-loaded', { detail: payload }));
      return payload;
    })
    .catch((err) => {
      if (__fileIndexErrorKey !== key) {
        __fileIndexErrorKey = key;
        console.error('files index fetch failed', err);
        showToast('Unable to load file list for the selected repo.');
      }
      throw err;
    })
    .finally(() => {
      __fileIndexPending.delete(key);
    });
  __fileIndexPending.set(key, pending);
  return pending;
}

function syncFilesIndexFor(room, base, options = {}) {
  const normalizedBase = normalizeFilesBase(base);
  return requestFilesIndex(normalizedBase, room || 'pm', options).catch(() => null);
}

function requestPmWorkspaceIndex(room) {
  const r = (room || 'pm').trim() || 'pm';
  if (__pmWsIndexCache.has(r)) return Promise.resolve(__pmWsIndexCache.get(r));
  if (__pmWsIndexPending.has(r)) return __pmWsIndexPending.get(r);
  const params = new URLSearchParams({ room: r });
  const pending = fetch(`/ui/files/pm_workspace_index?${params.toString()}`)
    .then((resp) => {
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      return resp.json();
    })
    .then((data) => {
      const payload = { ...data, fetchedAt: Date.now() };
      __pmWsIndexCache.set(r, payload);
      __pmWsIndexErrorRoom = null;
      document.dispatchEvent(new CustomEvent('files:pm-index-loaded', { detail: payload }));
      return payload;
    })
    .catch((err) => {
      if (__pmWsIndexErrorRoom !== r) {
        __pmWsIndexErrorRoom = r;
        console.error('pm workspace index fetch failed', err);
      }
      throw err;
    })
    .finally(() => {
      __pmWsIndexPending.delete(r);
    });
  __pmWsIndexPending.set(r, pending);
  return pending;
}

function initFilesBrowseForm(){
  const form = document.querySelector('[data-files-form]');
  if (!form) return;
  const select = form.querySelector('[data-files-select]') || form.querySelector('select[name="rel"]');
  if (!select) return;
  const options = Array.from(select.options || []);
  const stored = getStoredFilesBase();
  if (stored && options.some((opt) => opt.value === stored)) {
    select.value = stored;
    setStoredFilesBase(stored);
  } else if (select.value) {
    setStoredFilesBase(select.value);
  } else if (options.length) {
    select.value = options[0].value;
    setStoredFilesBase(select.value);
  }
  const sync = () => setStoredFilesBase(select.value || '.');
  form.addEventListener('submit', sync);
  select.addEventListener('change', sync);
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', initFilesBrowseForm);
} else {
  initFilesBrowseForm();
}

async function refreshFilesDropdown(preferredPath) {
  try {
    const select = document.getElementById('files-rel-select');
    if (!select) return;
    const resp = await fetch('/ui/repos/choices?force=1');
    if (!resp.ok) return;
    const data = await resp.json().catch(() => null);
    const choices = (data && Array.isArray(data.choices)) ? data.choices : [];
    const frag = document.createDocumentFragment();
    choices.forEach((c) => {
      const opt = document.createElement('option');
      opt.value = c.value;
      opt.textContent = c.label || c.value;
      frag.appendChild(opt);
    });
    const old = (preferredPath || '').trim() || select.value || getStoredFilesBase() || '.';
    select.innerHTML = '';
    select.appendChild(frag);
    const next = choices.some((c) => c.value === old) ? old : (choices[0] ? choices[0].value : '.');
    select.value = next;
    setStoredFilesBase(next);
  } catch {}
}

document.addEventListener('files:base-change', () => {
  __fileIndexCache.clear();
  __fileIndexPending.clear();
  __fileIndexErrorKey = null;
  __fileIndexMountErrorKey = null;
  syncActivePmFilesIndex(true);
});

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', () => syncActivePmFilesIndex());
} else {
  syncActivePmFilesIndex();
}

// Minimal SSE client that appends tokens to whichever panes are currently mounted
const __roomStreams = new Map(); // room -> { source, target }
const __roomBubbles = new Map(); // room -> { el, text }
const __roomAgentReplies = new Map(); // room -> { el, reasoningEl, agentEl, container, text }
const __roomCommandSessions = new Map(); // room -> Map(commandKey -> session)
const __roomPlans = new Map(); // room -> Map(planId -> planView)
const __roomStatus = new Map(); // room -> status
const __roomStatusNotes = new Map(); // room -> string note
const __pendingCodexAuth = new Map(); // room -> { popup }
const ROOM_STATUS_LABELS = {
  idle: 'Idle',
  pending: 'Queued…',
  running: 'Running…',
  error: 'Error'
};

// Persist in-flight "Thinking" text locally so auto-refresh can rehydrate it.
const THINKING_KEY_PREFIX = 'codex:thinking:';
const THINKING_TTL_MS = 6 * 60 * 60 * 1000; // 6 hours

function getThinkingKey(room) {
  return `${THINKING_KEY_PREFIX}${room}`;
}

function loadThinkingState(room) {
  if (!room) return null;
  try {
    const raw = localStorage.getItem(getThinkingKey(room));
    if (!raw) return null;
    const data = JSON.parse(raw);
    if (!data || (data.room && data.room !== room)) return null;
    const updated = Number(data.updatedAt) || 0;
    if (updated && Date.now() - updated > THINKING_TTL_MS) {
      localStorage.removeItem(getThinkingKey(room));
      return null;
    }
    return data;
  } catch (err) {
    return null;
  }
}

function storeThinkingState(room, state) {
  if (!room || !state) return;
  try {
    localStorage.setItem(
      getThinkingKey(room),
      JSON.stringify({ ...state, room, updatedAt: Date.now() })
    );
  } catch (err) {
    // Ignore storage errors (quota/private mode)
  }
}

function clearThinkingState(room) {
  if (!room) return;
  try { localStorage.removeItem(getThinkingKey(room)); } catch (err) {}
}

function persistAgentReplyState(entry, status) {
  if (!entry || !entry.room) return;
  const reasoningText = entry.reasoningText || '';
  const agentText = entry.agentText || '';
  if (!reasoningText.trim() && !agentText.trim()) return;
  storeThinkingState(entry.room, {
    itemId: entry.itemId || null,
    reasoningText,
    agentText,
    status: status || null,
  });
}

function rehydrateThinking(room, container) {
  const stored = loadThinkingState(room);
  if (!stored || !container) return;
  const reasoningText = (stored.reasoningText || '').trim();
  const agentText = (stored.agentText || '').trim();
  const lastBubble = getLastAgentBubble(room, container);
  const lastText = lastBubble ? ((lastBubble.querySelector('.msg-text')?.textContent || '').trim()) : '';

  // If the latest rendered agent bubble already contains the agent text, just restore reasoning to it.
  if (lastBubble && (!agentText || agentText === lastText)) {
    if (reasoningText) {
      let reasoningEl = lastBubble.querySelector('.msg-reasoning');
      if (!reasoningEl) {
        const details = document.createElement('details');
        details.className = 'msg-reasoning msg-reasoning-details';
        const summary = document.createElement('summary');
        summary.textContent = 'Thinking';
        const body = document.createElement('div');
        body.className = 'msg-reasoning-body';
        body.textContent = reasoningText;
        details.append(summary, body);
        const textNode = lastBubble.querySelector('.msg-text');
        if (textNode) textNode.before(details);
        else lastBubble.prepend(details);
        reasoningEl = details;
      } else if (reasoningEl.tagName.toLowerCase() === 'details') {
        const body = reasoningEl.querySelector('.msg-reasoning-body') || reasoningEl;
        body.textContent = reasoningText;
      } else {
        reasoningEl.textContent = reasoningText;
      }
      reasoningEl.hidden = false;
    }
    if (lastBubble.dataset && stored.itemId) {
      lastBubble.dataset.itemId = stored.itemId;
      lastBubble.dataset.live = '1';
    }
    const st = (stored.status || '').toLowerCase();
    if (st && ['done', 'completed', 'succeeded', 'success'].includes(st)) {
      finalizeAgentBubble(room);
    }
    scrollMessagesToBottom(container);
    return;
  }

  const entry = ensureAgentReply(room, container, stored.itemId);
  if (!entry) return;
  entry.reasoningText = stored.reasoningText || '';
  entry.agentText = stored.agentText || '';
  if (entry.reasoningEl) {
    entry.reasoningEl.hidden = !entry.reasoningText.trim();
    entry.reasoningEl.textContent = entry.reasoningText;
  }
  if (entry.agentEl) {
    const trimmed = entry.agentText.trim();
    entry.agentEl.hidden = !trimmed;
    entry.agentEl.innerHTML = '';
    if (trimmed) entry.agentEl.append(renderTextWithLinks(entry.agentText));
  }
  const st = (stored.status || '').toLowerCase();
  if (st && ['done', 'completed', 'succeeded', 'success'].includes(st)) {
    finalizeAgentBubble(room);
  }
  scrollMessagesToBottom(container);
}

function rehydrateAllThinking() {
  document.querySelectorAll('.messages[id^="msgs-"]').forEach((node) => {
    const match = node.id.match(/^msgs-(.+)$/);
    if (!match) return;
    rehydrateThinking(match[1], node);
  });
}

function escapeHtml(s) {
  return String(s || "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function getRoomStatusLabel(room, status) {
  if (__roomStatusNotes.has(room)) return __roomStatusNotes.get(room);
  return ROOM_STATUS_LABELS[status] || status;
}

function applyStatusToIndicator(room, status) {
  const indicator = document.querySelector(`[data-room-status="${room}"]`);
  if (!indicator) return;
  indicator.setAttribute('data-status', status);
  const label = indicator.querySelector('[data-room-status-label]');
  if (label) label.textContent = getRoomStatusLabel(room, status);
}

function syncRoomStatusIndicators() {
  document.querySelectorAll('[data-room-status]').forEach((node) => {
    const room = node.getAttribute('data-room-status');
    if (!room) return;
    const status = __roomStatus.get(room) || 'idle';
    if (!__roomStatus.has(room)) __roomStatus.set(room, status);
    applyStatusToIndicator(room, status);
  });
}

function setRoomStatus(room, status, note) {
  if (!room || !status) return;
  __roomStatus.set(room, status);
  if (note && note.trim()) {
    const trimmed = note.trim();
    const normalized = trimmed.length > 80 ? `${trimmed.slice(0, 77)}…` : trimmed;
    __roomStatusNotes.set(room, normalized);
  } else {
    __roomStatusNotes.delete(room);
  }
  applyStatusToIndicator(room, status);
  // Toggle typing indicator within the active reply bubble
  try {
    const entry = __roomAgentReplies.get(room);
    if (entry && entry.activityEl) {
      const s = (status || '').toLowerCase();
      entry.activityEl.hidden = !(['running','pending'].includes(s));
    }
  } catch {}
}

function describePayloadText(payload) {
  if (!payload || typeof payload !== 'object') return '';
  for (const key of ['text', 'message', 'detail']) {
    const val = payload[key];
    if (typeof val === 'string' && val.trim()) return val.trim();
  }
  const data = payload.data;
  if (typeof data === 'string' && data.trim()) return data.trim();
  if (data && typeof data === 'object') {
    for (const key of ['text', 'message', 'detail', 'error']) {
      const val = data[key];
      if (typeof val === 'string' && val.trim()) return val.trim();
    }
    const parts = [];
    for (const key of ['type', 'phase', 'name', 'id']) {
      const val = data[key];
      if (typeof val === 'string' && val.trim()) parts.push(val.trim());
    }
    const cmd = data.command || data.cmd;
    if (typeof cmd === 'string' && cmd.trim()) parts.push(cmd.trim());
    if (parts.length) return parts.join(' • ');
    try { return JSON.stringify(data); } catch {}
  }
  if (payload.code !== undefined && payload.code !== null) {
    return `exit code ${payload.code}`;
  }
  return '';
}

function appendLogBubble(container, room, text, kind = 'log') {
  if (!container || !text) return;
  // Avoid rendering duplicate consecutive log/status entries (common on initial connect)
  const reply = __roomAgentReplies.get(room);
  const last = reply && reply.el && reply.el.previousElementSibling
    ? reply.el.previousElementSibling
    : container.lastElementChild;
  if (last) {
    const sameKind = kind === 'status' ? last.classList.contains('msg-status') : last.classList.contains('msg-log');
    const body = last.querySelector('.msg-text');
    if (sameKind && body && body.textContent.trim() === text.trim()) {
      return;
    }
  }
  const div = document.createElement('div');
  const extraClass = kind === 'status' ? 'msg-status' : 'msg-log';
  div.className = `msg ${getRoomBubbleClass(room)} ${extraClass}`.trim();
  const body = document.createElement('div');
  body.className = 'msg-text';
  body.append(renderTextWithLinks(text));
  div.appendChild(body);
  const ts = document.createElement('div');
  ts.className = 'timestamp';
  ts.textContent = `${room} • ${kind}`;
  div.appendChild(ts);
  // Keep agent reply as the last bubble: insert logs above it if present
  if (reply && reply.el && reply.el.parentNode === container) {
    container.insertBefore(div, reply.el);
  } else {
    container.appendChild(div);
  }
  scrollMessagesToBottom(container);
}

function getRoomFromTarget(target) {
  if (!target || typeof target.closest !== 'function') return null;
  if (target.matches && target.matches('form[data-room]')) {
    return target.getAttribute('data-room');
  }
  const form = target.closest('form[data-room]');
  if (form) return form.getAttribute('data-room');
  const pane = target.closest('.pane[data-room]');
  if (pane) return pane.getAttribute('data-room');
  return null;
}

function getPaneForRoom(room) {
  if (!room) return null;
  const pane = document.getElementById(`pane-${room}`);
  if (pane) return pane;
  const msgs = document.getElementById(`msgs-${room}`);
  return msgs ? msgs.closest('.pane') : null;
}

function getRoomKind(room) {
  const pane = getPaneForRoom(room);
  const kind = pane && pane.getAttribute('data-kind');
  if (kind) return kind.toLowerCase();
  if ((room || '').toLowerCase().startsWith('pm')) return 'pm';
  return 'dev';
}

function getRoomBubbleClass(room) {
  return getRoomKind(room) === 'dev' ? 'from-dev' : 'from-pm';
}

function appendOrGrowBubble(container, room, text, isError) {
  if (!container) return;
  let entry = __roomBubbles.get(room);
  if (!entry) {
    const div = document.createElement('div');
    div.className = `msg ${getRoomBubbleClass(room)}`;
    if (isError) div.style.borderColor = 'var(--color-error)';
    div.innerHTML = `<span class=content></span><div class=timestamp>${room} • now</div>`;
    container.appendChild(div);
    entry = { el: div, text: '' };
    __roomBubbles.set(room, entry);
  }
  entry.text += text || '';
  const content = entry.el.querySelector('.content');
  if (content) content.innerHTML = escapeHtml(entry.text);
  scrollMessagesToBottom(container);
}

function removeStreamBubble(room) {
  const entry = __roomBubbles.get(room);
  if (!entry) return;
  try {
    if (entry.el && entry.el.isConnected) {
      entry.el.remove();
    }
  } catch {}
  __roomBubbles.delete(room);
}

function mergeStreamText(existing, incoming, status) {
  const current = existing || '';
  const chunk = incoming || '';
  if (!chunk) return current;
  if (!current) return chunk;
  const normalized = (status || '').toLowerCase();
  const isFinal = normalized && !['in_progress', 'pending', 'started'].includes(normalized);
  if (chunk === current) return current;
  if (chunk.startsWith(current) && isFinal) {
    return chunk;
  }
  if (current.endsWith(chunk)) {
    return current;
  }
  return current + chunk;
}

function getBubbleItemId(el) {
  if (!el || !el.dataset) return '';
  return el.dataset.itemId || '';
}

function isLiveAgentBubble(el) {
  if (!el) return false;
  if (el.classList.contains('msg-done')) return false;
  if (el.dataset && el.dataset.live === '1') return true;
  const ts = el.querySelector('.timestamp');
  if (ts && ts.textContent) {
    const txt = ts.textContent.toLowerCase();
    if (txt.includes('• now') || txt.endsWith(' now')) return true;
  }
  return false;
}

function markLastAgentBubbleDone(room) {
  const container = document.getElementById(`msgs-${room}`);
  if (!container) return;
  const kindClass = getRoomBubbleClass(room);
  const bubbles = Array.from(container.querySelectorAll('.msg')).filter((el) => {
    if (!el.classList.contains(kindClass)) return false;
    if (el.classList.contains('from-user')) return false;
    if (el.classList.contains('msg-log') || el.classList.contains('msg-status') || el.classList.contains('msg-error') || el.classList.contains('msg-patch')) return false;
    return true;
  });
  const last = bubbles.pop();
  if (!last) return;
  last.classList.add('msg-done');
  if (last.dataset) delete last.dataset.live;
  const ts = last.querySelector('.timestamp');
  if (!ts) return;
  const text = ts.textContent || `${room}`;
  const parts = text.split('•').map((t) => t.trim()).filter(Boolean);
  const role = parts.shift() || room;
  const time = parts.pop() || new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  ts.textContent = `${role} • done • ${time}`;
}

function finalizeAgentBubble(room) {
  const entry = __roomAgentReplies.get(room);
  const container = document.getElementById(`msgs-${room}`);
  const kindClass = getRoomBubbleClass(room);
  let bubble = entry && entry.el;
  if (!bubble || !bubble.isConnected) {
    const candidates = container
      ? Array.from(container.querySelectorAll(`.msg.${kindClass}`)).filter(
          (el) =>
            !el.classList.contains('from-user') &&
            !el.classList.contains('msg-log') &&
            !el.classList.contains('msg-status') &&
            !el.classList.contains('msg-error') &&
            !el.classList.contains('msg-patch')
        )
      : [];
    bubble = candidates.pop();
  }
  if (!bubble) return;
  const reasoningEl = bubble.querySelector('.msg-reasoning');
  if (reasoningEl && reasoningEl.textContent.trim()) {
    if (reasoningEl.tagName.toLowerCase() === 'details') {
      const summary = reasoningEl.querySelector('summary');
      if (summary && !summary.textContent.trim()) summary.textContent = 'Thinking';
    } else {
      const details = document.createElement('details');
      details.className = 'msg-reasoning msg-reasoning-details';
      const summary = document.createElement('summary');
      summary.textContent = 'Thinking';
      const body = document.createElement('div');
      body.className = 'msg-reasoning-body';
      body.textContent = reasoningEl.textContent;
      details.append(summary, body);
      reasoningEl.replaceWith(details);
    }
  }
}

function getLastAgentBubble(room, container) {
  if (!container) return null;
  const kindClass = getRoomBubbleClass(room);
  const bubbles = Array.from(container.querySelectorAll('.msg')).filter((el) => {
    if (!el.classList.contains(kindClass)) return false;
    if (el.classList.contains('from-user')) return false;
    if (el.classList.contains('msg-log') || el.classList.contains('msg-status') || el.classList.contains('msg-error') || el.classList.contains('msg-patch')) return false;
    return true;
  });
  return bubbles.pop() || null;
}

function clearAgentReply(room) {
  __roomAgentReplies.delete(room);
}

function ensureAgentReply(room, container, itemId) {
  if (!room || !container) return null;
  let entry = __roomAgentReplies.get(room);
  if (entry) {
    const targetChanged = entry.container !== container;
    const disconnected = !entry.el || !entry.el.isConnected;
    if (targetChanged || disconnected) {
      __roomAgentReplies.delete(room);
      entry = null;
    } else {
      entry.room = room;
    }
  }
  if (!entry) {
    if (itemId) {
      const existing = container.querySelector(`.msg.${getRoomBubbleClass(room)}[data-item-id="${itemId}"]`);
      if (existing) {
        entry = {
          el: existing,
          reasoningEl: existing.querySelector('.msg-reasoning'),
          activityEl: existing.querySelector('.msg-activity'),
          agentEl: existing.querySelector('.msg-agent-text') || existing.querySelector('.msg-text'),
          container,
          reasoningText: '',
          agentText: '',
          itemId,
          room,
        };
        existing.dataset.live = '1';
      }
    }
  }
  if (!entry) {
    const bubble = document.createElement('div');
    bubble.className = `msg ${getRoomBubbleClass(room)} msg-agent-reply`;
    bubble.dataset.live = '1';
    if (itemId) bubble.dataset.itemId = itemId;
    const body = document.createElement('div');
    body.className = 'msg-text';
    const reasoningEl = document.createElement('div');
    reasoningEl.className = 'msg-reasoning';
    reasoningEl.hidden = true;
    // activity indicator between reasoning and final text
    const activityEl = document.createElement('div');
    activityEl.className = 'msg-activity';
    activityEl.hidden = true;
    activityEl.setAttribute('aria-live', 'polite');
    activityEl.innerHTML = '<span class="dot"></span><span class="dot"></span><span class="dot"></span>';
    const agentEl = document.createElement('div');
    agentEl.className = 'msg-agent-text';
    agentEl.hidden = true;
    body.append(reasoningEl, activityEl, agentEl);
    const timestamp = document.createElement('div');
    timestamp.className = 'timestamp';
    timestamp.textContent = `${room} • now`;
    bubble.append(body, timestamp);
    container.appendChild(bubble);
    entry = {
      el: bubble,
      reasoningEl,
      activityEl,
      agentEl,
      container,
      reasoningText: '',
      agentText: '',
      itemId: itemId || null,
      room,
    };
  }
  if (itemId && !entry.itemId) {
    entry.itemId = itemId;
    if (entry.el && entry.el.dataset) entry.el.dataset.itemId = itemId;
  }
  __roomAgentReplies.set(room, entry);
  return entry;
}

function applyReasoningChunk(entry, text, status) {
  if (!entry || !entry.reasoningEl) return;
  entry.reasoningText = mergeStreamText(entry.reasoningText, text, status);
  const trimmed = entry.reasoningText.trim();
  entry.reasoningEl.hidden = trimmed.length === 0;
  entry.reasoningEl.textContent = entry.reasoningText;
  persistAgentReplyState(entry, status);
  scrollMessagesToBottom(entry.container);
}

function applyAgentMessageChunk(entry, text, status) {
  if (!entry || !entry.agentEl) return;
  entry.agentText = mergeStreamText(entry.agentText, text, status);
  const trimmed = entry.agentText.trim();
  entry.agentEl.hidden = trimmed.length === 0;
  entry.agentEl.innerHTML = '';
  if (trimmed.length) {
    entry.agentEl.append(renderTextWithLinks(entry.agentText));
  }
  persistAgentReplyState(entry, status);
  scrollMessagesToBottom(entry.container);
}

function dedupeAgentBubbles(room, container) {
  if (!container) return;
  const kindClass = getRoomBubbleClass(room);
  const bubbles = Array.from(container.querySelectorAll('.msg')).filter((el) => {
    if (!el.classList.contains(kindClass)) return false;
    if (el.classList.contains('from-user')) return false;
    if (el.classList.contains('msg-log') || el.classList.contains('msg-status') || el.classList.contains('msg-error') || el.classList.contains('msg-patch')) return false;
    return true;
  });
  if (bubbles.length < 2) return;
  const live = bubbles.filter((el) => isLiveAgentBubble(el));
  if (live.length > 1) {
    const keep = live[live.length - 1];
    live.slice(0, -1).forEach((el) => {
      if (el === keep) return;
      try { el.remove(); } catch {}
    });
  }
  const latest = bubbles[bubbles.length - 1];
  const latestId = getBubbleItemId(latest);
  if (latestId) {
    bubbles.slice(0, -1).forEach((el) => {
      if (getBubbleItemId(el) === latestId) {
        try { el.remove(); } catch {}
      }
    });
  }
  const latestText = extractBubbleText(latest);
  bubbles.slice(0, -1).forEach((el) => {
    const t = extractBubbleText(el);
    const eitherLive = isLiveAgentBubble(latest) || isLiveAgentBubble(el);
    const overlaps =
      eitherLive &&
      t &&
      latestText &&
      (t === latestText || latestText.startsWith(t) || t.startsWith(latestText));
    if ((t && latestText && t === latestText) || overlaps) {
      try { el.remove(); } catch {}
    }
  });
}

function extractBubbleText(el) {
  if (!el) return '';
  const agent = el.querySelector('.msg-agent-text');
  if (agent && agent.textContent) return agent.textContent.trim();
  const text = el.querySelector('.msg-text');
  return (text && text.textContent ? text.textContent.trim() : '').trim();
}

function getCommandSessions(room) {
  if (!room) return null;
  if (!__roomCommandSessions.has(room)) {
    __roomCommandSessions.set(room, new Map());
  }
  return __roomCommandSessions.get(room);
}

function clearCommandSessions(room) {
  if (!room) return;
  __roomCommandSessions.delete(room);
}

function uniqueCommandKey(base = 'cmd') {
  return `${base}-${Date.now().toString(36)}-${Math.random().toString(16).slice(2, 6)}`;
}

function describeCommandStatus(status) {
  const normalized = (status || '').toLowerCase();
  if (!normalized || normalized === 'running' || normalized === 'in_progress' || normalized === 'started') {
    return 'Running';
  }
  if (normalized === 'pending' || normalized === 'queued') return 'Pending';
  if (['completed', 'succeeded', 'done', 'success'].includes(normalized)) return 'Completed';
  if (['failed', 'errored', 'error', 'aborted'].includes(normalized)) return 'Failed';
  if (['cancelled', 'canceled'].includes(normalized)) return 'Cancelled';
  return status;
}

function setStreamLock(room, locked) {
  const container = document.getElementById(`msgs-${room}`);
  if (!container) return;
  if (locked) {
    container.dataset.streaming = '1';
  } else {
    delete container.dataset.streaming;
  }
}

document.body.addEventListener('htmx:beforeRequest', (evt) => {
  const target = evt.target || (evt.detail && evt.detail.target);
  if (!target || !target.dataset) return;
  if (target.dataset.streaming === '1') {
    evt.preventDefault();
    evt.stopPropagation();
  }
});

document.body.addEventListener('htmx:afterSwap', (evt) => {
  const target = evt.target || (evt.detail && evt.detail.target);
  if (!target || !target.id || !target.id.startsWith('msgs-')) return;
  const room = target.id.replace('msgs-', '');
  const entry = __roomAgentReplies.get(room);
  if (!entry || !entry.itemId) return;
  const found = target.querySelector(`.msg[data-item-id="${entry.itemId}"]`);
  if (!found) {
    __roomAgentReplies.delete(room);
    return;
  }
  entry.el = found;
  entry.container = target;
  entry.reasoningEl = found.querySelector('.msg-reasoning');
  entry.activityEl = found.querySelector('.msg-activity');
  entry.agentEl = found.querySelector('.msg-agent-text');
  found.dataset.live = '1';
  __roomAgentReplies.set(room, entry);
});

function isCommandStatusFinal(status) {
  const normalized = (status || '').toLowerCase();
  return ['completed', 'succeeded', 'done', 'failed', 'errored', 'error', 'aborted', 'cancelled', 'canceled'].includes(normalized);
}

function ensureCommandSession(room, container, payload) {
  if (!room || !container) return null;
  const sessions = getCommandSessions(room);
  if (!sessions) return null;
  const key = (payload && (payload.itemId || payload.command)) || uniqueCommandKey();
  let entry = sessions.get(key);
  if (!entry || !entry.el || !entry.el.isConnected) {
    const bubble = document.createElement('div');
    bubble.className = `msg ${getRoomBubbleClass(room)} msg-command`;
    const header = document.createElement('div');
    header.className = 'cmd-header';
    const badge = document.createElement('span');
    badge.className = 'cmd-badge';
    badge.textContent = 'Command';
    const code = document.createElement('code');
    code.className = 'cmd-code';
    const statusEl = document.createElement('span');
    statusEl.className = 'cmd-status';
    header.append(badge, code, statusEl);
    const output = document.createElement('pre');
    output.className = 'cmd-output';
    output.hidden = true;
    const ts = document.createElement('div');
    ts.className = 'timestamp';
    ts.textContent = `${room} • command`;
    bubble.append(header, output, ts);
    // Insert before agent reply to keep final agent message last
    const reply = __roomAgentReplies.get(room);
    if (reply && reply.el && reply.el.parentNode === container) {
      container.insertBefore(bubble, reply.el);
    } else {
      container.appendChild(bubble);
    }
    entry = {
      key,
      el: bubble,
      header,
      codeEl: code,
      statusEl,
      outputEl: output,
      container,
    };
    sessions.set(key, entry);
  }
  entry.key = key;
  entry.container = container;
  return entry;
}

function updateCommandSession(entry, payload) {
  if (!entry) return;
  const command = (payload && payload.command) || entry.codeEl.textContent || '';
  if (entry.codeEl) {
    entry.codeEl.textContent = command || '(shell)';
  }
  const status = payload && payload.status;
  if (entry.statusEl) {
    entry.statusEl.textContent = describeCommandStatus(status);
  }
  const output = (payload && typeof payload.output === 'string' ? payload.output : '') || '';
  if (entry.outputEl) {
    entry.outputEl.textContent = output;
    entry.outputEl.hidden = !output.trim();
  }
  scrollMessagesToBottom(entry.container);
}

function getPlanSessions(room) {
  if (!room) return null;
  if (!__roomPlans.has(room)) __roomPlans.set(room, new Map());
  return __roomPlans.get(room);
}

function clearPlans(room) {
  if (!room) return;
  __roomPlans.delete(room);
}

function renderPlanItems(listEl, items) {
  if (!listEl) return;
  listEl.innerHTML = '';
  const steps = Array.isArray(items) ? items : [];
  steps.forEach((step, idx) => {
    const row = document.createElement('li');
    row.className = 'plan-item';
    if (step && step.completed) row.classList.add('done');
    const check = document.createElement('span');
    check.className = 'plan-check';
    const text = document.createElement('span');
    text.className = 'plan-text';
    const label = (step && step.text) || `Step ${idx + 1}`;
    text.textContent = label;
    row.append(check, text);
    listEl.append(row);
  });
}

function ensurePlanView(room, container, key) {
  if (!room || !container) return null;
  const plans = getPlanSessions(room);
  if (!plans) return null;
  let entry = plans.get(key);
  if (!entry || !entry.el || !entry.el.isConnected) {
    const bubble = document.createElement('div');
    bubble.className = `msg ${getRoomBubbleClass(room)} msg-plan`;
    const header = document.createElement('div');
    header.className = 'plan-header';
    const title = document.createElement('div');
    title.className = 'plan-title';
    title.textContent = 'Plan';
    const status = document.createElement('span');
    status.className = 'plan-status';
    status.textContent = 'Updating';
    header.append(title, status);
    const list = document.createElement('ul');
    list.className = 'plan-list';
    const ts = document.createElement('div');
    ts.className = 'timestamp';
    ts.textContent = `${room} • plan`;
    bubble.append(header, list, ts);
    const reply = __roomAgentReplies.get(room);
    if (reply && reply.el && reply.el.parentNode === container) {
      container.insertBefore(bubble, reply.el);
    } else {
      container.appendChild(bubble);
    }
    entry = {
      key,
      el: bubble,
      listEl: list,
      statusEl: status,
      titleEl: title,
      container,
    };
    plans.set(key, entry);
  }
  entry.key = key;
  entry.container = container;
  return entry;
}

function applyPlanEvent(container, room, evt) {
  const plans = getPlanSessions(room);
  if (!plans || !container) return;
  const key = (evt && (evt.itemId || evt.id)) || 'plan';
  const entry = ensurePlanView(room, container, key);
  if (!entry) return;
  const phase = (evt && evt.phase ? evt.phase : '').toLowerCase();
  if (entry.statusEl) {
    if (phase === 'end') entry.statusEl.textContent = 'Done';
    else if (phase === 'start') entry.statusEl.textContent = 'Planned';
    else entry.statusEl.textContent = 'Updating';
  }
  if (entry.el) {
    if (phase === 'end') entry.el.classList.add('plan-done');
    else entry.el.classList.remove('plan-done');
  }
  renderPlanItems(entry.listEl, evt && evt.items);
  scrollMessagesToBottom(entry.container);
}

function closeRoomStream(room) {
  const state = __roomStreams.get(room);
  if (state && state.source) {
    try { state.source.close(); } catch {}
  }
  __roomStreams.delete(room);
  __roomBubbles.delete(room);
  __roomAgentReplies.delete(room);
  setStreamLock(room, false);
  clearCommandSessions(room);
}

function refreshTasks(room = 'pm') {
  if (!window.htmx) return;
  const el = document.getElementById(`tasks-${room}-inner`);
  if (!el) return;
  htmx.ajax('GET', `/ui/tasks/${room}`, { target: el, swap: 'innerHTML' });
}

function setRunSpecPreviewState(room, ready) {
  if (!room) return;
  const form = document.querySelector(`[data-run-spec-form][data-room="${room}"]`);
  if (!form) return;
  if (ready) {
    form.dataset.previewReady = '1';
  } else {
    delete form.dataset.previewReady;
    const input = form.querySelector('[data-run-spec-file]');
    if (input) input.value = '';
  }
}

function refreshAgentsList(includeArchived) {
  if (!window.htmx) return;
  const suffix = includeArchived ? '?include_archived=1' : '';
  htmx.ajax('GET', `/ui/agents${suffix}`, { target: '#agents-list', swap: 'innerHTML' });
}

function handleStreamPayload(room, payload) {
  const target = document.getElementById(`msgs-${room}`);
  if (!target) return;
  switch (payload.type) {
    case 'agents_changed': {
      try {
        const includeArchived = Boolean(document.getElementById('toggle-archived')?.checked);
        refreshAgentsList(includeArchived);
        // Keep Files dropdown current in case new projects are visible
        try { refreshFilesDropdown(); } catch {}
        const created = (payload && payload.data && Array.isArray(payload.data.created)) ? payload.data.created : [];
        if (created.length) {
          const names = created.map((c) => c.room || c.label || 'dev').join(', ');
          showToast(`Added ${created.length} DEV agent${created.length > 1 ? 's' : ''}: ${names}`);
        }
      } catch {}
      break;
    }
    case 'token':
      setRoomStatus(room, 'running');
      setStreamLock(room, true);
      appendOrGrowBubble(target, room, payload.text);
      break;
    case 'reasoning': {
      setRoomStatus(room, 'running', 'Reasoning');
      setStreamLock(room, true);
      removeStreamBubble(room);
      const entry = ensureAgentReply(room, target, payload.itemId);
      if (entry) applyReasoningChunk(entry, payload.text, payload.status);
      break;
    }
    case 'agent_message': {
      setRoomStatus(room, 'running');
      setStreamLock(room, true);
      removeStreamBubble(room);
      const entry = ensureAgentReply(room, target, payload.itemId);
      if (entry) applyAgentMessageChunk(entry, payload.text, payload.status);
      dedupeAgentBubbles(room, target);
      // Hide activity if this chunk is marked final
      try {
        const st = (payload.status || '').toLowerCase();
        if (['completed','succeeded','done','success'].includes(st)) {
          const e = __roomAgentReplies.get(room);
          if (e && e.activityEl) e.activityEl.hidden = true;
        }
      } catch {}
      break;
    }
    case 'command_execution': {
      setRoomStatus(room, 'running', 'Command');
      const entry = ensureCommandSession(room, target, payload);
      if (entry) {
        updateCommandSession(entry, payload);
        if (isCommandStatusFinal(payload.status)) {
          const sessions = getCommandSessions(room);
          if (sessions && entry.key) {
            sessions.delete(entry.key);
          }
        }
      }
      break;
    }
    case 'plan': {
      setRoomStatus(room, 'running', 'Plan');
      applyPlanEvent(target, room, payload);
      break;
    }
    case 'log': {
      const text = describePayloadText(payload);
      if (!text) break;
      const normalized = text.trim().toLowerCase();
      if (normalized === 'turn started') {
        setRoomStatus(room, 'running', 'Turn started');
        break;
      }
      if (normalized.startsWith('usage:')) {
        setRoomStatus(room, 'idle', text.replace(/^usage:\s*/i, 'Usage').trim() || 'Usage updated');
        break;
      }
      maybeLaunchPendingCodexAuth(room, payload.text || text);
      appendLogBubble(target, room, text, 'log');
      setRoomStatus(room, 'running', text || undefined);
      break;
    }
    case 'status': {
      const phase = (payload.phase || '').toLowerCase();
      const text = describePayloadText(payload) || ROOM_STATUS_LABELS[phase] || '';
      if (text) appendLogBubble(target, room, text, 'status');
      let status = 'running';
      if (phase === 'queued' || phase === 'pending') status = 'pending';
      else if (phase === 'error' || phase === 'failed') status = 'error';
      else if (phase === 'done' || phase === 'complete') status = 'idle';
      else if (phase === 'idle') status = 'idle';
      setRoomStatus(room, status, text || undefined);
      if (status === 'idle' || status === 'error') setStreamLock(room, false);
      __roomBubbles.delete(room);
      clearAgentReply(room);
      clearCommandSessions(room);
      break;
    }
    case 'tool':
      handleToolEvent(target, room, payload);
       setRoomStatus(room, 'running', payload.text || 'Tool');
      setStreamLock(room, false);
      __roomBubbles.delete(room);
      clearAgentReply(room);
      clearCommandSessions(room);
      break;
    case 'patch':
      appendPatchBubble(target, room, payload.text);
      setRoomStatus(room, 'running', 'Patch ready');
      setStreamLock(room, false);
      __roomBubbles.delete(room);
      clearAgentReply(room);
      clearCommandSessions(room);
      break;
    case 'error': {
      clearPendingCodexAuth(room, true);
      const msg = describePayloadText(payload) || 'Adapter error';
      appendOrGrowBubble(target, room, `Error: ${msg}`, true);
      setRoomStatus(room, 'error', msg);
      showToast(msg, 'error');
      setStreamLock(room, false);
      __roomBubbles.delete(room);
      clearAgentReply(room);
      clearCommandSessions(room);
      break;
    }
    case 'done': {
      clearPendingCodexAuth(room, true);
      const entry = __roomAgentReplies.get(room);
      if (entry) {
        persistAgentReplyState(entry, 'done');
      } else {
        const existing = loadThinkingState(room);
        if (existing) storeThinkingState(room, { ...existing, status: 'done' });
      }
      markLastAgentBubbleDone(room);
      finalizeAgentBubble(room);
      setRoomStatus(room, 'idle');
      setStreamLock(room, false);
      __roomBubbles.delete(room);
      clearAgentReply(room);
      clearCommandSessions(room);
      clearPlans(room);
      try {
        if (room === 'pm' || room.startsWith('pm')) refreshTasks(room);
      } catch {}
      break;
    }
    default:
      break;
  }
}

function createRoomStream(room, target) {
  const state = { target, source: null };
  try {
    state.source = new EventSource(`/events/${room}`);
  } catch (err) {
    console.error('SSE unavailable', err);
    return state;
  }
  state.source.onerror = () => {
    showToast(`Connection lost for ${room}, retrying…`);
    setRoomStatus(room, 'error', 'Stream lost');
    setStreamLock(room, false);
  };
  state.source.onmessage = (event) => {
    let payload = null;
    try {
      payload = JSON.parse(event.data);
    } catch {
      return;
    }
    handleStreamPayload(room, payload);
  };
  return state;
}

function syncRoomStreams() {
  const desired = new Set();
  document.querySelectorAll('.messages[id^="msgs-"]').forEach((node) => {
    const match = node.id.match(/^msgs-(.+)$/);
    if (!match) return;
    const room = match[1];
    desired.add(room);
    const existing = __roomStreams.get(room);
    if (existing) {
      if (existing.target !== node) {
        existing.target = node;
        __roomBubbles.delete(room);
        __roomAgentReplies.delete(room);
        clearCommandSessions(room);
      }
      return;
    }
    __roomStreams.set(room, createRoomStream(room, node));
  });
  Array.from(__roomStreams.keys()).forEach((room) => {
    if (!desired.has(room)) {
      closeRoomStream(room);
    }
  });
}

const __syncStreamsNow = () => {
  syncRoomStreams();
  syncRoomStatusIndicators();
  rehydrateAllThinking();
};
if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', __syncStreamsNow);
} else {
  __syncStreamsNow();
}
document.body.addEventListener('htmx:afterSwap', __syncStreamsNow);

document.body.addEventListener('htmx:beforeRequest', (event) => {
  const target = event.target;
  if (!(target instanceof HTMLFormElement)) return;
  if (!target.matches('form[data-clear-on-send]')) return;
  const room = target.getAttribute('data-room');
  if (room) {
    clearThinkingState(room);
    setRoomStatus(room, 'pending');
  }
});

function handleSendFailure(event) {
  const room = getRoomFromTarget(event.target);
  if (room) setRoomStatus(room, 'error', 'Send failed');
}

document.body.addEventListener('htmx:responseError', handleSendFailure);
document.body.addEventListener('htmx:sendError', handleSendFailure);

document.body.addEventListener('click', (event) => {
  const trigger = event.target.closest('[data-codex-login]');
  if (!trigger) return;
  event.preventDefault();
  requestCodexAuthLogin(trigger.getAttribute('data-codex-login'), trigger);
});

// Agents UI: add menu and pane toggling
window.agentAddMenu = function () {
  const el = document.createElement('div');
  el.style.position = 'fixed'; el.style.inset = '0'; el.style.background = 'rgba(0,0,0,.4)'; el.style.display = 'grid'; el.style.placeItems = 'center'; el.style.zIndex = 1000;
  el.innerHTML = `
  <div style="background:#111; border:1px solid var(--color-outline); padding:16px; border-radius:12px; width:420px; color:var(--color-on-surface)">
    <div style="font-weight:600; margin-bottom:10px;">Add Agent</div>
    <form id="agent-form" style="display:grid; gap:10px;">
      <label>Kind
        <select name="kind" class="input" style="width:100%">
          <option value="dev">DEV</option>
          <option value="pm">PM</option>
        </select>
      </label>
      <label>Label
        <input name="label" class="input" placeholder="e.g., DEV API" />
      </label>
      <label>Path (for DEV working repo)
        <input name="path" class="input" placeholder="relative path or absolute" />
      </label>
      <div id="agent-path-hint" style="color:#aaa; font-size:12px; line-height:1.3; display:none; margin-top:-6px;">
        Tip: enter a new project name (no slashes) to create it under your configured top-level projects folder.
      </div>
      <div style="display:flex; gap:8px; justify-content:flex-end;">
        <button type="button" class="icon-btn" id="agent-cancel">Cancel</button>
        <button type="submit" class="btn">Add</button>
      </div>
    </form>
  </div>`;
  document.body.appendChild(el);
  el.querySelector('#agent-cancel').onclick = () => el.remove();
  el.addEventListener('click', (e) => { if (e.target === el) el.remove(); });
  const kindSelect = el.querySelector('select[name="kind"]');
  const pathInput = el.querySelector('input[name="path"]');
  const pathHint = el.querySelector('#agent-path-hint');
  const autoFillPath = () => {
    if (!pathInput) return;
    pathInput.value = window.currentFilesBase || '.';
    pathInput.dataset.autofilled = '1';
  };
  if (kindSelect && kindSelect.value === 'dev') {
    autoFillPath();
    if (pathHint) pathHint.style.display = '';
  }
  if (kindSelect && pathInput) {
    kindSelect.addEventListener('change', () => {
      if (kindSelect.value === 'dev') {
        if (!pathInput.value || pathInput.dataset.autofilled === '1') {
          autoFillPath();
        }
        if (pathHint) pathHint.style.display = '';
      } else {
        pathInput.dataset.autofilled = '0';
        pathInput.value = '';
        if (pathHint) pathHint.style.display = 'none';
      }
    });
    pathInput.addEventListener('input', () => {
      pathInput.dataset.autofilled = '0';
    });
  }
  el.querySelector('#agent-form').onsubmit = async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const resp = await fetch('/ui/agents/add', { method: 'POST', body: fd });
    let data = null; try { data = await resp.json(); } catch {}
    if (window.htmx) { htmx.ajax('GET', '/ui/agents', { target: '#agents-list', swap: 'innerHTML' }); }
    // Ensure Files dropdown reflects any new project immediately
    refreshFilesDropdown();
    if (data && data.room) {
      const side = (data.kind === 'pm') ? 'left' : 'right';
      loadPane(side, data.room);
    }
    el.remove();
  };
};

function resolveInitialRoom(slot) {
  const host = document.getElementById(`pane-${slot}`);
  if (!host) return null;
  const pane = host.querySelector('.pane');
  if (!pane) return null;
  const id = pane.id || '';
  if (id.startsWith('pane-')) return id.slice(5);
  return pane.getAttribute('data-room') || null;
}

let __left = resolveInitialRoom('left') || 'pm';
let __right = resolveInitialRoom('right');
let __single = null;
let __singleOriginSlot = null;
let __pairSeed = null;
let __clickTimer = null;
const AGENT_CLICK_DELAY_MS = 260;

function markActiveCards() {
  document.querySelectorAll('.agent-card').forEach((el) => {
    const r = el.getAttribute('data-room');
    const isSingle = Boolean(__single && r === __single);
    const isLeft = !__single && r === __left;
    const isRight = !__single && r === __right;
    el.classList.toggle('is-left', isLeft);
    el.classList.toggle('is-right', isRight);
    el.classList.toggle('is-single', isSingle);
    if (isSingle) el.setAttribute('data-side', 'FULL');
    else if (isLeft) el.setAttribute('data-side', 'L');
    else if (isRight) el.setAttribute('data-side', 'R');
    else el.removeAttribute('data-side');
  });
}

function handleCtrlPair(room) {
  if (!room) return;
  if (__single) exitSinglePane();
  if (!__pairSeed || __pairSeed === room) {
    loadPane('right', room);
    __pairSeed = room;
    showToast('Ctrl+click another agent to open both panes');
    return;
  }
  const first = __pairSeed;
  __pairSeed = null;
  loadPane('left', first);
  loadPane('right', room);
}

function handleAgentSelection(payload) {
  const room = payload.room;
  const kind = (payload.kind || '').toLowerCase();
  if (!room) return;
  if (payload.ctrl) {
    handleCtrlPair(room);
    return;
  }
  __pairSeed = null;
  if (__single) exitSinglePane();
  const side = kind === 'pm' ? 'left' : 'right';
  loadPane(side, room);
}

function handleAgentDoubleClick(room) {
  __pairSeed = null;
  if (!room) return;
  if (__single === room) {
    exitSinglePane();
    return;
  }
  loadPane('single', room);
}

document.addEventListener('click', (e) => {
  const card = e.target.closest('.agent-card');
  if (!card) return;
  const payload = {
    room: card.getAttribute('data-room'),
    kind: card.getAttribute('data-kind') || 'dev',
    ctrl: Boolean(e.ctrlKey || e.metaKey),
  };
  if (__clickTimer) clearTimeout(__clickTimer);
  __clickTimer = setTimeout(() => {
    __clickTimer = null;
    handleAgentSelection(payload);
  }, AGENT_CLICK_DELAY_MS);
});

document.addEventListener('dblclick', (e) => {
  const card = e.target.closest('.agent-card');
  if (!card) return;
  e.preventDefault();
  if (__clickTimer) { clearTimeout(__clickTimer); __clickTimer = null; }
  handleAgentDoubleClick(card.getAttribute('data-room'));
});

window.addEventListener('keyup', (e) => {
  if (e.key === 'Control' || e.key === 'Meta') {
    __pairSeed = null;
  }
});

// Context menu for agents (right-click)
let __agentMenu;
function ensureAgentMenu() {
  if (__agentMenu) return __agentMenu;
  const m = document.createElement('div');
  m.className = 'context-menu';
  m.style.display = 'none';
  m.innerHTML = `
    <button data-act="export">Export chat…</button>
    <button data-act="archive">Archive</button>
    <button data-act="delete" class="danger">Delete…</button>
  `;
  document.body.appendChild(m);
  __agentMenu = m;
  const hide = () => { m.style.display = 'none'; };
  window.addEventListener('scroll', hide, true);
  window.addEventListener('click', (e) => {
    if (!m.contains(e.target)) hide();
  });
  return m;
}

function openAgentMenuFor(card, x, y) {
  const room = card.getAttribute('data-room');
  const kind = (card.getAttribute('data-kind') || '').toLowerCase();
  const menu = ensureAgentMenu();
  const isArchived = card.getAttribute('data-archived') === '1';
  // Build menu contents per state
  menu.innerHTML = `
    <button data-act="export">Export chat…</button>
    ${isArchived ? '<button data-act="unarchive">Unarchive</button>' : '<button data-act="archive">Archive</button>'}
    <button data-act="delete" class="danger">Delete…</button>
  `;
  // Disable destructive actions on PM
  [...menu.querySelectorAll('button[data-act]')].forEach((btn) => {
    const act = btn.getAttribute('data-act');
    btn.disabled = (room === 'pm' && (act === 'archive' || act === 'delete'));
  });
  menu.style.left = `${x}px`;
  menu.style.top = `${y}px`;
  menu.style.display = 'block';

  const onClick = async (e) => {
    const btn = e.target.closest('button[data-act]');
    if (!btn) return;
    const act = btn.getAttribute('data-act');
    menu.style.display = 'none';
    const includeArchived = Boolean(document.getElementById('toggle-archived')?.checked);
    if (act === 'export') {
      window.open(`/ui/agents/${encodeURIComponent(room)}/export`, '_blank');
      return;
    }
    if (act === 'archive') {
      const resp = await fetch(`/ui/agents/${encodeURIComponent(room)}/archive`, { method: 'POST' });
      if (resp.ok) {
        if (window.htmx) { htmx.ajax('GET', `/ui/agents${includeArchived ? '?include_archived=1' : ''}`, { target: '#agents-list', swap: 'innerHTML' }); }
        showToast(`Archived ${room}`);
      } else {
        showToast('Archive failed');
      }
      return;
    }
    if (act === 'unarchive') {
      const resp = await fetch(`/ui/agents/${encodeURIComponent(room)}/unarchive`, { method: 'POST' });
      if (resp.ok) {
        if (window.htmx) { htmx.ajax('GET', `/ui/agents${includeArchived ? '?include_archived=1' : ''}`, { target: '#agents-list', swap: 'innerHTML' }); }
        showToast(`Unarchived ${room}`);
      } else {
        showToast('Unarchive failed');
      }
      return;
    }
    if (act === 'delete') {
      if (!confirm(`Delete ${room} and all its chat? This cannot be undone.`)) return;
      const resp = await fetch(`/ui/agents/${encodeURIComponent(room)}/delete`, { method: 'POST' });
      if (resp.ok) {
        if (window.htmx) { htmx.ajax('GET', `/ui/agents${includeArchived ? '?include_archived=1' : ''}`, { target: '#agents-list', swap: 'innerHTML' }); }
        showToast(`Deleted ${room}`);
        // Clear panes if this room was visible
        if (__left === room) loadPane('left', 'pm');
        if (__right === room) { __right = null; const host = document.getElementById('pane-right'); if (host) host.innerHTML = ''; }
        if (__single === room) exitSinglePane();
      } else {
        showToast('Delete failed');
      }
      return;
    }
  };
  // One-shot binding per open
  menu.addEventListener('click', onClick, { once: true });
}

document.addEventListener('contextmenu', (e) => {
  const card = e.target.closest('.agent-card');
  if (!card) return;
  e.preventDefault();
  openAgentMenuFor(card, e.clientX, e.clientY);
});

// Toggle: show archived agents
window.toggleShowArchived = function (on) {
  try { localStorage.setItem('agents.showArchived', on ? '1' : '0'); } catch {}
  if (window.htmx) {
    htmx.ajax('GET', `/ui/agents${on ? '?include_archived=1' : ''}`, { target: '#agents-list', swap: 'innerHTML' });
  }
};

// Initialize toggle from localStorage and refresh list if needed
(function initShowArchivedToggle() {
  const stored = (typeof localStorage !== 'undefined') ? localStorage.getItem('agents.showArchived') : null;
  const on = stored === '1';
  const checkbox = document.getElementById('toggle-archived');
  if (checkbox) {
    checkbox.checked = on;
  }
  // If on, and agents list exists, refresh to include archived
  if (on && window.htmx) {
    const target = document.getElementById('agents-list');
    if (target) {
      htmx.ajax('GET', '/ui/agents?include_archived=1', { target: '#agents-list', swap: 'innerHTML' });
    }
  }
})();

function adoptPaneIntoSingle(room) {
  __singleOriginSlot = null;
  if (!room) return false;
  const singleHost = document.getElementById('pane-single');
  if (!singleHost) return false;
  const slot = __left === room ? 'left' : (__right === room ? 'right' : null);
  if (!slot) return false;
  const origin = document.getElementById(`pane-${slot}`);
  if (!origin) return false;
  const pane = origin.querySelector('.pane[data-room]');
  if (!pane) return false;
  if (pane.getAttribute('data-room') !== room) return false;
  origin.innerHTML = '';
  singleHost.innerHTML = '';
  singleHost.appendChild(pane);
  __singleOriginSlot = slot;
  return true;
}

// Helpers for external calls
function loadPane(side, room){
  if (!room) return;
  if (side === 'single') {
    if (__single) exitSinglePane();
    __single = room;
    const layout = document.querySelector('.content');
    if (layout) layout.classList.add('single-pane-mode');
    const reused = adoptPaneIntoSingle(room);
    if (!reused && window.htmx) {
      htmx.ajax('GET', `/ui/pane/${room}`, { target: '#pane-single', swap: 'innerHTML' });
    }
    localStorage.setItem('pane.single', room);
  } else {
    exitSinglePane();
    const target = side === 'left' ? '#pane-left' : '#pane-right';
    if (window.htmx) htmx.ajax('GET', `/ui/pane/${room}`, { target, swap: 'innerHTML' });
    if (side === 'left') { __left = room; localStorage.setItem('pane.left', room); }
    else { __right = room; localStorage.setItem('pane.right', room); }
  }
  markActiveCards();
  markActivePanes();
  syncActivePmFilesIndex();
}

function exitSinglePane(){
  if (!__single) return;
  __single = null;
  const layout = document.querySelector('.content');
  if (layout) layout.classList.remove('single-pane-mode');
  const single = document.getElementById('pane-single');
  if (single) {
    const pane = single.querySelector('.pane[data-room]');
    if (pane && __singleOriginSlot) {
      const target = document.getElementById(`pane-${__singleOriginSlot}`);
      if (target) {
        target.innerHTML = '';
        target.appendChild(pane);
      }
    }
    single.innerHTML = '';
  }
  __singleOriginSlot = null;
  localStorage.removeItem('pane.single');
  markActiveCards();
  markActivePanes();
  syncActivePmFilesIndex();
  syncRoomStreams();
}

// Restore last selection after load
window.addEventListener('DOMContentLoaded', () => {
  const lsLeft = localStorage.getItem('pane.left');
  const lsRight = localStorage.getItem('pane.right');
  const lsSingle = localStorage.getItem('pane.single');
  if (lsSingle) {
    loadPane('single', lsSingle);
  } else {
    if (lsLeft && lsLeft !== __left) loadPane('left', lsLeft);
    if (lsRight && lsRight !== __right) loadPane('right', lsRight);
  }
  markActiveCards();
  markActivePanes();
});

// Re-mark cards after agents list swaps
document.body.addEventListener('htmx:afterSwap', (e) => {
  try {
    const tgt = e.detail && e.detail.target;
    if (tgt && tgt.id === 'agents-list') markActiveCards();
    if (tgt && (tgt.id === 'pane-left' || tgt.id === 'pane-right' || tgt.id === 'pane-single')) {
      markActivePanes();
      const pane = tgt.querySelector('.pane[data-room]');
      if (pane) {
        const paneRoom = pane.getAttribute('data-room');
        if (paneRoom) {
          __roomAgentReplies.delete(paneRoom);
          __roomBubbles.delete(paneRoom);
          clearCommandSessions(paneRoom);
        }
        syncComposerContext(paneRoom);
      }
      syncActivePmFilesIndex();
    }
  } catch {}
});

// Clear composer inputs after successful sends to keep UX tidy
document.body.addEventListener('htmx:afterRequest', (event) => {
  const target = event.target;
  if (!(target instanceof HTMLFormElement)) return;
  if (!target.hasAttribute('data-clear-on-send')) return;
  const detail = event.detail || {};
  const status = detail.xhr ? detail.xhr.status : null;
  const successful = detail.successful ?? (typeof status === 'number' ? status >= 200 && status < 400 : true);
  if (!successful) return;
  target.reset();
  const room = target.getAttribute('data-room');
  if (room) clearComposerContext(room);
});

function markActivePanes(){
  const L = document.getElementById('pane-left');
  const R = document.getElementById('pane-right');
  const S = document.getElementById('pane-single');
  const layout = document.querySelector('.content');
  if (L) L.classList.toggle('active-left', !__single);
  if (R) R.classList.toggle('active-right', !__single);
  if (S) S.classList.toggle('active-single', Boolean(__single));
  if (layout) layout.classList.toggle('single-pane-mode', Boolean(__single));
}

// File browser helper: spawn a DEV agent rooted at the selected path
window.newDevAgent = async function (path) {
  let cwd = (path || '').trim();
  if (!cwd) {
    cwd = (window.currentFilesBase || '.').trim();
  }
  if (!cwd) {
    showToast('Select a path in Files first.');
    return;
  }
  const fd = new FormData();
  fd.append('kind', 'dev');
  fd.append('path', cwd);
  const normalized = cwd.replace(/\\/g, '/').replace(/\/+/g, '/').replace(/\/$/, '');
  const labelSource = normalized.split('/').filter(Boolean).pop() || cwd;
  if (labelSource) {
    fd.append('label', `DEV ${labelSource}`);
  }
  try {
    const resp = await fetch('/ui/agents/add', { method: 'POST', body: fd });
    if (!resp.ok) {
      const msg = await resp.text();
      throw new Error(msg || 'Failed to add agent');
    }
    const data = await resp.json().catch(() => null);
    if (window.htmx) {
      htmx.ajax('GET', '/ui/agents', { target: '#agents-list', swap: 'innerHTML' });
    }
    // Keep Files selector in sync after quick-add
    refreshFilesDropdown();
    if (data && data.room) {
      loadPane('right', data.room);
      showToast(`DEV agent ${data.room} ready (cwd: ${cwd})`);
    } else {
      showToast('DEV agent created.');
    }
  } catch (err) {
    console.error(err);
    showToast('Unable to create DEV agent.');
  }
};

// Right-click on a file row should reveal its action menu immediately
(function enableFileContextMenus(){
  const CLASS_OPEN = 'file-row-context-open';
  let currentRow = null;

  const findRow = (target) => {
    if (!target) return null;
    if (target.classList && target.classList.contains('file-row')) return target;
    if (typeof target.closest === 'function') return target.closest('.file-row');
    return null;
  };

  const closeRow = (row) => {
    if (!row) return;
    row.removeEventListener('mouseleave', handleRowMouseLeave);
    row.classList.remove(CLASS_OPEN);
    const menu = row.querySelector('.file-actions');
    if (menu) menu.style.removeProperty('--file-actions-offset');
    if (currentRow === row) currentRow = null;
  };

  const handleRowMouseLeave = (event) => {
    const row = event.currentTarget;
    const next = event.relatedTarget;
    if (!row) return;
    if (next && row.contains(next)) return;
    closeRow(row);
  };

  const computeMenuOffset = (row, sourceEvent) => {
    if (!row) return null;
    const menu = row.querySelector('.file-actions');
    if (!menu) return null;
    const rowRect = row.getBoundingClientRect();
    if (!rowRect) return null;
    const rowWidth = row.scrollWidth || rowRect.width || 0;
    if (!rowWidth) return null;
    const pointerX = sourceEvent ? sourceEvent.clientX : rowRect.left;
    const relativeX = Math.min(Math.max(pointerX - rowRect.left, 0), rowWidth);
    const menuWidth = menu.scrollWidth || menu.offsetWidth || 0;
    const baseOffset = relativeX - 16; // keep menu slightly to the left of cursor
    const maxOffset = Math.max(0, rowWidth - menuWidth);
    return `${Math.max(0, Math.min(baseOffset, maxOffset))}px`;
  };

  const openRow = (row, sourceEvent) => {
    if (!row) return;
    if (currentRow && currentRow !== row) closeRow(currentRow);
    row.removeEventListener('mouseleave', handleRowMouseLeave);
    currentRow = row;
    const offset = computeMenuOffset(row, sourceEvent);
    if (offset) {
      const menu = row.querySelector('.file-actions');
      if (menu) menu.style.setProperty('--file-actions-offset', offset);
    }
    row.classList.add(CLASS_OPEN);
    row.addEventListener('mouseleave', handleRowMouseLeave);
  };

  document.addEventListener('contextmenu', (event) => {
    const row = findRow(event.target);
    if (!row) {
      closeRow(currentRow);
      return;
    }
    event.preventDefault();
    openRow(row, event);
  });

  document.addEventListener('click', (event) => {
    const row = findRow(event.target);
    if (row && row === currentRow) return;
    closeRow(currentRow);
  });

  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') closeRow(currentRow);
  });

  document.body.addEventListener('htmx:afterSwap', (event) => {
    const detail = event.detail || {};
    if (detail.target && detail.target.id === 'files-list') closeRow(currentRow);
  });
})();

const __composerContext = new Map(); // room -> { files: [...], images: [...] }

function getActiveComposerRoom(kind) {
  const target = (kind || 'dev').toLowerCase() === 'pm' ? 'pm' : 'dev';
  if (__single) {
    const singleKind = getRoomKind(__single);
    return singleKind === target ? __single : null;
  }
  return target === 'pm' ? __left : __right;
}

function syncActivePmFilesIndex(force = false) {
  const room = getActiveComposerRoom('pm') || 'pm';
  const base = normalizeFilesBase(window.currentFilesBase);
  return syncFilesIndexFor(room, base, { force });
}

function syncComposerContext(room) {
  if (!room) return;
  const state = __composerContext.get(room);
  const input = document.querySelector(`[data-context-input="${room}"]`);
  const wrap = document.querySelector(`[data-context-room="${room}"]`);
  const pills = document.querySelector(`[data-context-pills="${room}"]`);
  if (!input || !wrap || !pills) return;
  const hasFiles = state && Array.isArray(state.files) && state.files.length > 0;
  const hasImages = state && Array.isArray(state.images) && state.images.length > 0;
  if (!hasFiles && !hasImages) {
    input.value = '';
    wrap.hidden = true;
    pills.innerHTML = '';
    return;
  }
  const payload = {};
  if (hasFiles) payload.files = state.files;
  if (hasImages) payload.images = state.images;
  input.value = JSON.stringify(payload);
  wrap.hidden = false;
  pills.innerHTML = '';
  if (hasFiles) {
    state.files.forEach((file) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'context-pill';
      btn.setAttribute('data-context-room', room);
      btn.setAttribute('data-context-path', file.path);
      btn.setAttribute('data-context-kind', 'file');
      const label = file.display || file.path;
      btn.title = file.truncated ? `${label} (truncated)` : label;
      btn.innerHTML = `<span class="context-pill-label">${escapeHtml(label)}</span><span class="context-pill-dismiss">×</span>`;
      pills.appendChild(btn);
    });
  }
  if (hasImages) {
    state.images.forEach((img) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'context-pill';
      btn.setAttribute('data-context-room', room);
      btn.setAttribute('data-context-path', img.path);
      btn.setAttribute('data-context-kind', 'image');
      const label = img.display || img.path;
      btn.title = label;
      btn.innerHTML = `<span class="context-pill-label">🖼 ${escapeHtml(label)}</span><span class="context-pill-dismiss">×</span>`;
      pills.appendChild(btn);
    });
  }
}

function addComposerContext(room, payload) {
  if (!room || !payload || typeof payload.content !== 'string') return;
  const path = (payload.path || '').trim();
  if (!path) return;
  const file = {
    path,
    display: (payload.display || path).trim() || path,
    content: payload.content,
    bytes: Number(payload.bytes) || payload.content.length,
    truncated: Boolean(payload.truncated),
  };
  const state = __composerContext.get(room) || { files: [] };
  const idx = state.files.findIndex((entry) => entry.path === path);
  if (idx >= 0) state.files[idx] = file;
  else state.files.push(file);
  __composerContext.set(room, state);
  syncComposerContext(room);
}

function removeComposerContext(room, path, kind = 'file') {
  if (!room || !path) return;
  const state = __composerContext.get(room);
  if (!state) return;
  if (kind === 'image') {
    state.images = (state.images || []).filter((entry) => entry.path !== path);
  } else {
    state.files = (state.files || []).filter((entry) => entry.path !== path);
  }
  const remainingFiles = state.files && state.files.length;
  const remainingImages = state.images && state.images.length;
  if (!remainingFiles && !remainingImages) {
    __composerContext.delete(room);
  } else {
    __composerContext.set(room, state);
  }
  syncComposerContext(room);
}

function clearComposerContext(room) {
  if (!room) return;
  __composerContext.delete(room);
  const input = document.querySelector(`[data-context-input="${room}"]`);
  if (input) input.value = '';
  const wrap = document.querySelector(`[data-context-room="${room}"]`);
  if (wrap) wrap.hidden = true;
  const pills = document.querySelector(`[data-context-pills="${room}"]`);
  if (pills) pills.innerHTML = '';
}

function isImagePath(path) {
  const p = (path || '').toLowerCase();
  return /\.(png|jpe?g|gif|webp|bmp|svg|avif)$/i.test(p);
}

function attachImageContext(kind, relPath) {
  const targetRoom = getActiveComposerRoom(kind);
  if (!targetRoom) {
    showToast(kind === 'pm' ? 'Open the PM pane first.' : 'Add or focus a DEV agent first.');
    return;
  }
  const path = (relPath || '').trim();
  if (!path) return;
  const img = { path, display: path };
  const state = __composerContext.get(targetRoom) || { files: [], images: [] };
  state.images = state.images || [];
  if (!state.images.find((e) => e.path === path)) state.images.push(img);
  __composerContext.set(targetRoom, state);
  syncComposerContext(targetRoom);
  showToast(`Attached image ${path} to ${targetRoom}`);
}

window.attachFileContext = async function(kind, relPath) {
  const targetRoom = getActiveComposerRoom(kind);
  if (!targetRoom) {
    showToast(kind === 'pm' ? 'Open the PM pane first.' : 'Add or focus a DEV agent first.');
    return;
  }
  const path = (relPath || '').trim();
  if (!path) return;
  if (isImagePath(path)) {
    attachImageContext(kind, path);
    return;
  }
  try {
    const resp = await fetch(`/ui/snippet?path=${encodeURIComponent(path)}`);
    if (!resp.ok) {
      const text = await resp.text();
      throw new Error(text || 'Failed to fetch snippet');
    }
    const data = await resp.json();
    addComposerContext(targetRoom, data);
    showToast(`Attached ${data.display || data.path} to ${targetRoom}`);
  } catch (err) {
    console.error(err);
    showToast('Unable to attach file context.');
  }
};

document.addEventListener('click', (event) => {
  const clearBtn = event.target.closest('[data-context-clear]');
  if (clearBtn) {
    const room = clearBtn.getAttribute('data-context-clear');
    clearComposerContext(room);
    return;
  }
  const pill = event.target.closest('.context-pill');
  if (pill && pill.hasAttribute('data-context-path')) {
    const room = pill.getAttribute('data-context-room');
    const path = pill.getAttribute('data-context-path');
    const kind = pill.getAttribute('data-context-kind') || 'file';
    removeComposerContext(room, path, kind);
  }
});

// File preview overlay streamed via SSE for remote-friendly access
(function setupFilePreviewOverlay(){
  const overlay = document.getElementById('file-preview-overlay');
  if (!overlay) return;
  const titleEl = document.getElementById('file-preview-title');
  const metaEl = document.getElementById('file-preview-meta');
  const bodyEl = document.getElementById('file-preview-body');
  const closeBtn = overlay.querySelector('[data-preview-close]');
  let source = null;
  const state = {
    mode: null,
    truncated: false,
    limit: null,
    buffer: '',
    path: null,
    node: null,
    noteAdded: false,
  };

  const setBodyNode = (node) => {
    bodyEl.innerHTML = '';
    if (node) {
      bodyEl.appendChild(node);
      state.node = node;
    } else {
      state.node = null;
    }
    state.noteAdded = false;
  };

  const makePlaceholder = (text) => {
    const div = document.createElement('div');
    div.className = 'preview-placeholder';
    div.textContent = text;
    return div;
  };

  const makeSpinner = (text) => {
    const div = document.createElement('div');
    div.className = 'preview-spinner';
    div.textContent = text || 'Loading preview…';
    return div;
  };

  const makeErrorNode = (text) => {
    const div = document.createElement('div');
    div.className = 'preview-error';
    div.textContent = text;
    return div;
  };

  const stopStream = () => {
    if (source) {
      source.close();
      source = null;
    }
  };

  const closeOverlay = () => {
    stopStream();
    overlay.classList.remove('open');
    overlay.setAttribute('aria-hidden', 'true');
    titleEl.textContent = 'Preview';
    metaEl.textContent = 'Right-click a file to open its preview.';
    state.path = null;
    state.mode = null;
    state.truncated = false;
    state.limit = null;
    setBodyNode(makePlaceholder('Select a file from the sidebar to see its contents here.'));
  };

  const ensureOverlayOpen = () => {
    overlay.classList.add('open');
    overlay.setAttribute('aria-hidden', 'false');
  };

  const ensureTextNode = () => {
    if (!state.node || state.node.tagName !== 'PRE') {
      const pre = document.createElement('pre');
      pre.className = 'preview-code';
      pre.textContent = '';
      setBodyNode(pre);
    }
    return state.node;
  };

  const ensureImageNode = (altText) => {
    if (!state.node || state.node.tagName !== 'IMG') {
      const img = document.createElement('img');
      img.className = 'preview-image';
      setBodyNode(img);
    }
    if (altText) state.node.alt = altText;
    return state.node;
  };

  const bytesToHuman = (value) => {
    if (typeof value !== 'number' || !isFinite(value) || value < 0) return '';
    const units = ['B', 'KB', 'MB', 'GB'];
    let v = value;
    let idx = 0;
    while (v >= 1024 && idx < units.length - 1) {
      v /= 1024;
      idx += 1;
    }
    const fixed = v >= 10 || idx === 0 ? v.toFixed(0) : v.toFixed(1);
    return `${fixed} ${units[idx]}`;
  };

  const appendTruncationNote = () => {
    if (!state.truncated || state.noteAdded) return;
    const note = document.createElement('div');
    note.className = 'preview-note';
    const limitText = typeof state.limit === 'number' ? bytesToHuman(state.limit) : 'the configured limit';
    note.textContent = `Preview truncated to ${limitText}. Open the file locally to view everything.`;
    bodyEl.appendChild(note);
    state.noteAdded = true;
  };

  const handleMeta = (payload) => {
    state.mode = payload.mode;
    state.truncated = Boolean(payload.truncated);
    state.limit = typeof payload.limit === 'number' ? payload.limit : null;
    state.buffer = '';
    state.path = payload.path || state.path;
    titleEl.textContent = state.path || 'Preview';
    const parts = [];
    if (payload.mime) parts.push(payload.mime);
    if (typeof payload.size === 'number') parts.push(bytesToHuman(payload.size));
    if (state.truncated) parts.push('truncated');
    metaEl.textContent = parts.join(' • ');
    if (state.mode === 'text') {
      ensureTextNode();
    } else if (state.mode === 'image') {
      ensureImageNode(state.path || 'Preview image');
    } else {
      setBodyNode(makeErrorNode('Unsupported preview type.'));
    }
  };

  const handleChunk = (payload) => {
    if (state.mode && state.mode !== 'text') return;
    const target = ensureTextNode();
    state.buffer += String(payload.chunk || '');
    target.textContent = state.buffer;
  };

  const handleImage = (payload) => {
    const target = ensureImageNode(state.path || 'Preview image');
    const mime = payload.mime || 'image/*';
    target.src = `data:${mime};base64,${payload.data || ''}`;
  };

  const handleError = (payload) => {
    metaEl.textContent = 'Preview failed';
    setBodyNode(makeErrorNode(payload.message || 'Unable to load preview.'));
    stopStream();
  };

  const handleComplete = () => {
    stopStream();
    appendTruncationNote();
  };

  const startPreviewStream = (path) => {
    stopStream();
    state.mode = null;
    state.truncated = false;
    state.limit = null;
    state.buffer = '';
    state.path = path;
    state.noteAdded = false;
    ensureOverlayOpen();
    metaEl.textContent = 'Loading preview…';
    setBodyNode(makeSpinner('Loading preview…'));

    try {
      const url = `/preview?path=${encodeURIComponent(path)}`;
      source = new EventSource(url);
      source.onmessage = (event) => {
        let payload;
        try {
          payload = JSON.parse(event.data);
        } catch {
          return;
        }
        switch (payload.type) {
          case 'preview-meta':
            handleMeta(payload);
            break;
          case 'preview-chunk':
            handleChunk(payload);
            break;
          case 'preview-image':
            handleImage(payload);
            break;
          case 'preview-error':
            handleError(payload);
            break;
          case 'preview-complete':
            handleComplete();
            break;
          default:
            break;
        }
      };
      source.onerror = () => {
        if (!overlay.classList.contains('open')) return;
        handleError({ message: 'Connection lost while loading preview.' });
      };
    } catch (err) {
      console.error('preview stream error', err);
      handleError({ message: 'Preview connection could not be opened.' });
    }
  };

  window.previewFile = (path) => {
    if (!path) return;
    startPreviewStream(path);
  };

window.selectRunSpecPath = (path, room) => {
  const resolveRoom = () => {
    if (room) return room;
    const form = document.querySelector('[data-run-spec-form][data-room]');
    if (form && form.dataset.room) return form.dataset.room;
    return 'pm';
  };
  const roomId = resolveRoom();
  const targetId = `tasks-${roomId}-inner`;
  const findForm = () => document.querySelector(`[data-run-spec-form][data-room="${roomId}"]`);

  const applyPath = (form) => {
    if (!form) {
      showToast('Run Spec form not ready — open Tasks & Timeline and try again');
      return;
    }
    const input = form.querySelector('[data-run-spec-path]');
    const label = form.querySelector('[data-run-spec-label]');
    if (input) input.value = path || '';
    if (label) label.textContent = path ? `Spec: ${path}` : 'No file selected';
    showToast(path ? `Run Spec set to ${path}` : 'Cleared Run Spec path');
    if (path && window.htmx) {
      const values = {};
      const fd = new FormData(form);
      fd.forEach((value, key) => {
        if (value instanceof File) return;
        values[key] = value;
      });
      htmx.ajax('POST', `/ui/upload/${roomId}?preview=1`, {
        target: `#${targetId}`,
        swap: 'innerHTML',
        values,
      });
    }
  };

  const existing = findForm();
  if (existing) {
    applyPath(existing);
    return;
  }

  const target = document.getElementById(targetId);
  if (!window.htmx || !target) {
    showToast('Open the Tasks & Timeline pane to choose a Run Spec file');
    return;
  }
  const onSwap = (evt) => {
    if (evt.target !== target) return;
    document.body.removeEventListener('htmx:afterSwap', onSwap);
    applyPath(findForm());
  };
  document.body.addEventListener('htmx:afterSwap', onSwap);
  showToast('Loading Tasks & Timeline pane for Run Spec…');
  htmx.ajax('GET', `/ui/tasks/${roomId}`, {
    target: `#${targetId}`,
    swap: 'innerHTML',
  });
};

document.body.addEventListener('run-spec-previewed', (event) => {
  try {
    const room = event.detail && event.detail.room;
    setRunSpecPreviewState(room, true);
    showToast('Run Spec loaded for review');
  } catch {}
});

document.body.addEventListener('run-spec-started', (event) => {
  try {
    const room = event.detail && event.detail.room;
    setRunSpecPreviewState(room, false);
    showToast('Run Spec started');
  } catch {}
});

document.addEventListener('click', (event) => {
  const btn = event.target.closest('[data-run-spec-start]');
  if (!btn) return;
  const form = btn.closest('[data-run-spec-form]');
  if (!form) return;
  const room = form.dataset.room || 'pm';
  if (form.dataset.previewReady === '1' && window.htmx) {
    event.preventDefault();
    htmx.ajax('POST', `/ui/run_spec/start/${room}`, {
      target: `#tasks-${room}-inner`,
      swap: 'innerHTML',
    });
    return;
  }
  if (typeof form.requestSubmit === 'function') {
    form.requestSubmit();
  } else {
    form.submit();
  }
});

document.addEventListener('change', (event) => {
  const input = event.target.closest('[data-run-spec-file]');
  if (!input) return;
  const form = input.closest('[data-run-spec-form]');
  if (!form) return;
  const label = form.querySelector('[data-run-spec-label]');
  if (!label) return;
  const file = input.files && input.files[0];
  label.textContent = file ? `Spec: ${file.name}` : 'No file selected';
});

  if (closeBtn) closeBtn.addEventListener('click', closeOverlay);
  overlay.addEventListener('click', (event) => {
    if (event.target === overlay) closeOverlay();
  });
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && overlay.classList.contains('open')) {
      event.stopPropagation();
      closeOverlay();
    }
  });
})();

// Multiline input behavior: Enter to send; Ctrl+Enter to newline
document.addEventListener("keydown", (e) => {
  const ta = e.target;
  if (!(ta instanceof HTMLTextAreaElement)) return;
  // If slash menu is open for this textarea, let slash handler own Enter/Tab
  const ss = ta.__slashState;
  if (ss && ss.visible && e.key === "Enter") {
    // Do not submit while selecting a slash command
    e.preventDefault();
    return;
  }
  if (e.key === "Enter") {
    if (e.ctrlKey || e.metaKey || e.shiftKey) {
      // insert newline at cursor
      e.preventDefault();
      const start = ta.selectionStart;
      const end = ta.selectionEnd;
      const v = ta.value;
      ta.value = v.slice(0, start) + "\n" + v.slice(end);
      ta.selectionStart = ta.selectionEnd = start + 1;
    } else {
      // submit the enclosing form
      e.preventDefault();
      const form = ta.closest("form");
      if (form && form.requestSubmit) form.requestSubmit();
    }
  }
});

function appendPatchBubble(container, room, patchText) {
  const div = document.createElement("div");
  div.className = `msg ${getRoomBubbleClass(room)}`;
  const toolbar = document.createElement("div");
  toolbar.style.display = "flex";
  toolbar.style.gap = "8px";
  toolbar.style.marginBottom = "6px";
  const btnCopy = document.createElement("button");
  btnCopy.className = "icon-btn";
  btnCopy.type = "button";
  btnCopy.textContent = "Copy";
  btnCopy.onclick = async () => {
    try { await navigator.clipboard.writeText(patchText); showToast("Patch copied"); } catch {}
  };
  const btnApply = document.createElement("button");
  btnApply.className = "icon-btn";
  btnApply.type = "button";
  btnApply.textContent = "Apply (simulate)";
  btnApply.onclick = async () => {
    const fd = new FormData();
    fd.append("patch", patchText);
    await fetch(`/ui/apply/${room}`, { method: 'POST', body: fd });
    showToast("Simulated apply queued");
  };
  toolbar.append(btnCopy, btnApply);
  div.appendChild(toolbar);
  const pre = document.createElement("div");
  pre.className = "diff";
  pre.append(...renderDiffLines(patchText));
  div.appendChild(pre);
  const ts = document.createElement("div");
  ts.className = "timestamp";
  ts.textContent = `${room} • patch`;
  div.appendChild(ts);
  // Insert before agent reply to keep final agent message last
  const reply = __roomAgentReplies.get(room);
  if (reply && reply.el && reply.el.parentNode === container) {
    container.insertBefore(div, reply.el);
  } else {
    container.appendChild(div);
  }
  scrollMessagesToBottom(container);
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
  div.className = `msg ${getRoomBubbleClass(room)}`;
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
  // Insert before agent reply to keep final agent message last
  const reply = __roomAgentReplies.get(room);
  if (reply && reply.el && reply.el.parentNode === container) {
    container.insertBefore(div, reply.el);
  } else {
    container.appendChild(div);
  }
  scrollMessagesToBottom(container);
}

// Grouped tool sessions (start/end)
const __toolSessions = new Map(); // room -> Map(name -> session)
function handleToolEvent(container, room, evt) {
  if (!__toolSessions.has(room)) __toolSessions.set(room, new Map());
  const sessions = __toolSessions.get(room);
  const key = evt.name || "command";
  if (evt.phase === "start") {
    const div = document.createElement("div");
    div.className = `msg ${getRoomBubbleClass(room)}`;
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
    scrollMessagesToBottom(container);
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
      scrollMessagesToBottom(container);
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

function renderTextWithLinks(text = '') {
  const frag = document.createDocumentFragment();
  if (!text) return frag;
  const regex = /(https?:\/\/[^\s]+)/gi;
  let lastIndex = 0;
  let match;
  while ((match = regex.exec(text)) !== null) {
    if (match.index > lastIndex) {
      frag.append(document.createTextNode(text.slice(lastIndex, match.index)));
    }
    const url = match[0];
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.textContent = url;
    anchor.target = '_blank';
    anchor.rel = 'noreferrer noopener';
    frag.append(anchor);
    lastIndex = match.index + url.length;
  }
  if (lastIndex < text.length) {
    frag.append(document.createTextNode(text.slice(lastIndex)));
  }
  return frag;
}


function openCodexAuthPlaceholder() {
  try {
    const popup = window.open('', '_blank');
    if (popup && popup.document) {
      popup.document.write(
        '<!doctype html><title>Codex Login</title><body style="font-family:sans-serif;background:#0b0b0b;color:#e6e6e6;padding:24px;">Waiting for Codex login URL…<br /><small>You can keep this tab open; it will update once the CLI prints the link.</small></body>'
      );
      popup.document.close();
      try { popup.opener = null; } catch {}
    }
    return popup;
  } catch {
    return null;
  }
}

function registerPendingCodexAuth(room, popup) {
  if (!room) return;
  __pendingCodexAuth.set(room, { popup });
}

function clearPendingCodexAuth(room, closePopup = false) {
  const entry = __pendingCodexAuth.get(room);
  if (!entry) return;
  __pendingCodexAuth.delete(room);
  if (closePopup && entry.popup && !entry.popup.closed) {
    try { entry.popup.close(); } catch {}
  }
}

function renderCodexLinkInPopup(popup, url) {
  try {
    popup.document.open();
    popup.document.write(
      `<!doctype html><title>Codex Login</title><body style="font-family:sans-serif;background:#0b0b0b;color:#e6e6e6;padding:24px;">Tap <a href="${url}" style="color:#8ab4f8;">here</a> to open the Codex login flow.<br /><small>If the link doesn't open automatically, copy it into a new tab:</small><br /><code style="word-break:break-all;display:block;margin-top:12px;">${url}</code></body>`
    );
    popup.document.close();
    return true;
  } catch {
    return false;
  }
}

function attemptPopupNavigation(popup, url) {
  if (!popup || popup.closed) return false;
  try {
    popup.location.replace(url);
    if (popup.focus) popup.focus();
    return true;
  } catch {}
  try {
    popup.location.href = url;
    if (popup.focus) popup.focus();
    return true;
  } catch {}
  return renderCodexLinkInPopup(popup, url);
}

function maybeLaunchPendingCodexAuth(room, text) {
  if (!room || !text || !__pendingCodexAuth.has(room)) return;
  const match = String(text).match(/https:\/\/auth\.openai\.com\/[^\s"']+/i);
  if (!match) return;
  const url = match[0];
  const entry = __pendingCodexAuth.get(room);
  __pendingCodexAuth.delete(room);
  let opened = false;
  if (entry && entry.popup) {
    opened = attemptPopupNavigation(entry.popup, url);
  }
  if (!opened) {
    try {
      const win = window.open(url, '_blank');
      if (win) {
        try { win.opener = null; } catch {}
      }
      opened = true;
    } catch {
      opened = false;
    }
  }
  showToast(opened ? 'Codex login opened.' : 'Codex login ready – copy the link from the pane.');
}

async function requestCodexAuthLogin(room, triggerButton) {
  const targetRoom = (room || '').trim() || 'pm';
  const body = new FormData();
  body.append('room', targetRoom);
  clearPendingCodexAuth(targetRoom, true);
  const placeholder = openCodexAuthPlaceholder();
  if (triggerButton) {
    triggerButton.disabled = true;
    triggerButton.dataset.loading = '1';
  }
  try {
    const resp = await fetch('/ui/codex/auth/login', {
      method: 'POST',
      body,
      credentials: 'same-origin'
    });
    if (resp.ok) {
      registerPendingCodexAuth(targetRoom, placeholder);
      showToast('Codex auth login started — follow the stream in this pane.');
    } else {
      if (placeholder && !placeholder.closed) {
        try { placeholder.close(); } catch {}
      }
      let msg = 'Unable to start Codex auth login';
      try {
        const data = await resp.json();
        if (data && data.error) msg = data.error;
      } catch {}
      showToast(msg);
    }
  } catch (err) {
    if (placeholder && !placeholder.closed) {
      try { placeholder.close(); } catch {}
    }
    showToast('Failed to reach Codex auth login endpoint');
  } finally {
    if (triggerButton) {
      triggerButton.disabled = false;
      delete triggerButton.dataset.loading;
    }
  }
}

const SLASH_COMMANDS = Array.isArray(window.slashCommands) ? window.slashCommands : [];
const __slashInputs = new WeakSet();

function normalizeSlashCommands() {
  return SLASH_COMMANDS.map((entry) => {
    const command = typeof entry.command === 'string' ? entry.command.trim() : '';
    if (!command.startsWith('/')) return null;
    const options = Array.isArray(entry.options)
      ? entry.options
          .map((opt) => (typeof opt === 'string' ? opt.trim() : ''))
          .filter(Boolean)
      : [];
    const uniqueOptions = Array.from(new Set(options));
    return {
      command,
      usage: (entry.usage && entry.usage.trim()) || command,
      description: entry.description || '',
      options: uniqueOptions,
    };
  }).filter(Boolean);
}

const __normalizedSlashCommands = normalizeSlashCommands();
const __slashCommandMap = new Map(
  __normalizedSlashCommands.map((cmd) => [cmd.command, cmd])
);

function getSlashPrefix(textarea) {
  if (!textarea) return null;
  const value = textarea.value || '';
  const caret = typeof textarea.selectionStart === 'number' ? textarea.selectionStart : value.length;
  const raw = value.slice(0, caret);
  if (raw.includes('\n')) return null;
  const trimmed = raw.trimStart();
  if (trimmed.length !== raw.length) return null; // require slash at start of line
  if (!trimmed.startsWith('/')) return null;
  const spaceIdx = trimmed.indexOf(' ');
  if (spaceIdx !== -1 && caret > spaceIdx) return null;
  return trimmed.slice(1).toLowerCase();
}

function filterSlashCommands(prefix) {
  if (!__normalizedSlashCommands.length || prefix === null) return [];
  const query = prefix.replace(/^[\s]+/, '');
  if (!query || query === '?') return __normalizedSlashCommands;
  return __normalizedSlashCommands.filter((cmd) => cmd.command.slice(1).toLowerCase().startsWith(query));
}

function getSlashCommandContext(textarea) {
  if (!textarea) return null;
  const value = textarea.value || '';
  if (value.includes('\n')) return null;
  const trimmed = value.trimStart();
  if (!trimmed.startsWith('/')) return null;
  const firstSpace = trimmed.indexOf(' ');
  if (firstSpace === -1) return null;
  const tokens = trimmed
    .slice(firstSpace + 1)
    .split(/\s+/)
    .filter(Boolean);
  if (tokens.length > 1) return null;
  const caret = typeof textarea.selectionStart === 'number' ? textarea.selectionStart : value.length;
  const before = value.slice(0, caret).trimStart();
  if (!before.startsWith('/')) return null;
  if (before.indexOf(' ') === -1) return null;
  const prefix = before.slice(before.indexOf(' ') + 1);
  return { command: trimmed.slice(0, firstSpace), prefix };
}

function filterSlashOptions(context, provider) {
  if (!context) return [];
  if (provider && provider !== 'codex-local') return [];
  const entry = __slashCommandMap.get(context.command);
  if (!entry || !entry.options || !entry.options.length) return [];
  const query = (context.prefix || '').trim().toLowerCase();
  if (!query) return entry.options;
  return entry.options.filter((opt) => opt.toLowerCase().startsWith(query));
}

function hideSlashMenu(state) {
  if (!state) return;
  state.visible = false;
  state.matches = [];
  state.activeIndex = 0;
  if (state.menu) {
    state.menu.hidden = true;
    state.menu.innerHTML = '';
  }
}

function hideSlashOptions(state) {
  if (!state) return;
  state.optionsVisible = false;
  state.optionMatches = [];
  state.optionActiveIndex = 0;
  state.optionContext = null;
  if (state.optionMenu) {
    state.optionMenu.hidden = true;
    state.optionMenu.innerHTML = '';
  }
}

function renderSlashOptionsMenu(state, matches) {
  if (!state || !state.optionMenu) return;
  state.optionMatches = matches;
  if (state.optionActiveIndex >= matches.length) {
    state.optionActiveIndex = Math.max(0, matches.length - 1);
  }
  state.optionMenu.innerHTML = '';
  matches.forEach((value, idx) => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'slash-menu-item';
    if (idx === state.optionActiveIndex) btn.classList.add('active');
    btn.dataset.slashOptionIndex = String(idx);
    btn.dataset.slashOptionValue = value;
    const title = document.createElement('div');
    title.className = 'slash-menu-title';
    title.textContent = value;
    btn.appendChild(title);
    state.optionMenu.appendChild(btn);
  });
  state.optionMenu.hidden = false;
  state.optionsVisible = true;
}

function renderSlashMenu(state, matches) {
  if (!state || !state.menu) return;
  state.matches = matches;
  if (state.activeIndex >= matches.length) state.activeIndex = Math.max(0, matches.length - 1);
  state.menu.innerHTML = '';
  matches.forEach((match, idx) => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'slash-menu-item';
    if (idx === state.activeIndex) btn.classList.add('active');
    btn.dataset.slashIndex = String(idx);
    btn.dataset.slashCmd = match.command;
    const title = document.createElement('div');
    title.className = 'slash-menu-title';
    title.textContent = match.usage;
    const desc = document.createElement('div');
    desc.className = 'slash-menu-desc';
    desc.textContent = match.description;
    btn.append(title, desc);
    state.menu.appendChild(btn);
  });
  state.menu.hidden = false;
  state.visible = true;
}

function moveSlashSelection(state, delta) {
  if (!state || !state.visible) return;
  const total = state.matches.length;
  if (!total) return;
  state.activeIndex = (state.activeIndex + delta + total) % total;
  const buttons = state.menu.querySelectorAll('.slash-menu-item');
  buttons.forEach((btn, idx) => {
    if (idx === state.activeIndex) btn.classList.add('active');
    else btn.classList.remove('active');
  });
}

function moveSlashOptionSelection(state, delta) {
  if (!state || !state.optionsVisible) return;
  const total = state.optionMatches.length;
  if (!total) return;
  state.optionActiveIndex = (state.optionActiveIndex + delta + total) % total;
  const buttons = state.optionMenu.querySelectorAll('.slash-menu-item');
  buttons.forEach((btn, idx) => {
    if (idx === state.optionActiveIndex) btn.classList.add('active');
    else btn.classList.remove('active');
  });
}

function applySlashCommand(state, match) {
  if (!state || !match) return;
  const textarea = state.textarea;
  const value = textarea.value || '';
  const firstBreak = value.search(/\s/);
  const remainder = firstBreak >= 0 ? value.slice(firstBreak) : '';
  const keep = remainder ? (remainder.startsWith(' ') ? remainder : ` ${remainder}`) : ' ';
  textarea.value = `${match.command}${keep}`;
  const caret = match.command.length + 1;
  requestAnimationFrame(() => {
    textarea.setSelectionRange(caret, caret);
    textarea.focus();
  });
  hideSlashMenu(state);
  if (Array.isArray(match.options) && match.options.length) {
    state.optionActiveIndex = 0;
    requestAnimationFrame(() => updateSlashOptionsMenu(state));
  } else {
    hideSlashOptions(state);
  }
}

function updateSlashMenu(state) {
  if (!state) return;
  const prefix = getSlashPrefix(state.textarea);
  const matches = filterSlashCommands(prefix);
  if (!matches.length) {
    hideSlashMenu(state);
    return;
  }
  // Preserve current selection if prefix hasn't changed and list is stable
  const prevPrefix = state.prefix || null;
  const prevMatches = state.matches || [];
  const prevIndex = state.activeIndex || 0;
  const samePrefix = prefix === prevPrefix;
  const sameList =
    prevMatches.length === matches.length &&
    prevMatches.every((m, i) => m.command === matches[i].command);
  if (!state.visible || !samePrefix || !sameList) {
    // Reset only on first open or when list actually changed
    state.activeIndex = 0;
  } else {
    // Keep prior selection within bounds
    state.activeIndex = Math.min(prevIndex, Math.max(0, matches.length - 1));
  }
  state.prefix = prefix;
  renderSlashMenu(state, matches);
}

function applySlashOption(state, option) {
  if (!state || !state.textarea) return;
  const choice = typeof option === 'string' ? option : '';
  if (!choice) {
    hideSlashOptions(state);
    return;
  }
  const textarea = state.textarea;
  const raw = textarea.value || '';
  const leadingMatch = raw.match(/^\s*/);
  const leading = leadingMatch ? leadingMatch[0] : '';
  const trimmed = raw.slice(leading.length);
  if (!trimmed.startsWith('/')) return;
  const firstSpace = trimmed.indexOf(' ');
  if (firstSpace === -1) return;
  const tailStart = leading.length + firstSpace + 1;
  const tail = raw.slice(tailStart);
  const firstBreak = tail.search(/\s/);
  const remainder = firstBreak === -1 ? '' : tail.slice(firstBreak);
  const suffix = remainder || ' ';
  const commandPart = trimmed.slice(0, firstSpace);
  textarea.value = `${leading}${commandPart} ${choice}${suffix}`;
  const caret = (leading + commandPart + ' ' + choice).length + 1;
  requestAnimationFrame(() => {
    textarea.setSelectionRange(caret, caret);
    textarea.focus();
  });
  hideSlashOptions(state);
}

function updateSlashOptionsMenu(state) {
  if (!state) return;
  const context = getSlashCommandContext(state.textarea);
  const matches = filterSlashOptions(context, state.provider);
  if (!matches.length) {
    hideSlashOptions(state);
    return;
  }
  const prevContext = state.optionContext;
  const sameCommand = prevContext && context && prevContext.command === context.command;
  const prevMatches = state.optionMatches || [];
  const sameList =
    prevMatches.length === matches.length &&
    prevMatches.every((val, idx) => val === matches[idx]);
  if (!state.optionsVisible || !sameCommand || !sameList) {
    state.optionActiveIndex = 0;
  } else {
    state.optionActiveIndex = Math.min(state.optionActiveIndex, matches.length - 1);
  }
  state.optionContext = context;
  renderSlashOptionsMenu(state, matches);
}

function updateSlashMenus(state) {
  updateSlashMenu(state);
  updateSlashOptionsMenu(state);
}

function setupSlashInput(textarea) {
  if (!textarea || __slashInputs.has(textarea)) return;
  const root = textarea.closest('[data-slash-root]');
  if (!root) return;
  const menu = root.querySelector('[data-slash-menu]');
  if (!menu) return;
  const optionMenu = root.querySelector('[data-slash-options-menu]');
  const provider = root.getAttribute('data-provider') || '';
  const state = {
    textarea,
    menu,
    optionMenu,
    provider,
    visible: false,
    matches: [],
    activeIndex: 0,
    optionsVisible: false,
    optionMatches: [],
    optionActiveIndex: 0,
    optionContext: null,
  };
  textarea.__slashState = state;
  menu.addEventListener('mousedown', (event) => {
    const item = event.target.closest('[data-slash-index]');
    if (!item) return;
    event.preventDefault();
    const idx = Number(item.getAttribute('data-slash-index'));
    const match = state.matches[idx];
    if (match) applySlashCommand(state, match);
  });
  if (optionMenu) {
    optionMenu.addEventListener('mousedown', (event) => {
      const item = event.target.closest('[data-slash-option-index]');
      if (!item) return;
      event.preventDefault();
      const idx = Number(item.getAttribute('data-slash-option-index'));
      const option = state.optionMatches[idx];
      applySlashOption(state, option);
    });
  }
  textarea.addEventListener('input', () => updateSlashMenus(state));
  textarea.addEventListener('focus', () => updateSlashMenus(state));
  textarea.addEventListener('blur', () =>
    setTimeout(() => {
      hideSlashMenu(state);
      hideSlashOptions(state);
    }, 120)
  );
  textarea.addEventListener('keydown', (event) => {
    const optionsOpen = state.optionsVisible;
    const commandsOpen = state.visible;
    if (!optionsOpen && !commandsOpen) return;
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      if (optionsOpen) moveSlashOptionSelection(state, 1);
      else moveSlashSelection(state, 1);
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      if (optionsOpen) moveSlashOptionSelection(state, -1);
      else moveSlashSelection(state, -1);
    } else if (event.key === 'Enter' || event.key === 'Tab') {
      event.preventDefault();
      if (optionsOpen) {
        const option = state.optionMatches[state.optionActiveIndex];
        applySlashOption(state, option);
      } else {
        const match = state.matches[state.activeIndex];
        applySlashCommand(state, match);
      }
    } else if (event.key === 'Escape') {
      event.preventDefault();
      hideSlashMenu(state);
      hideSlashOptions(state);
    }
  });
  __slashInputs.add(textarea);
}

function initSlashMenus() {
  document.querySelectorAll('textarea[data-slash-input]').forEach((textarea) => setupSlashInput(textarea));
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', initSlashMenus);
} else {
  initSlashMenus();
}
document.body.addEventListener('htmx:afterSwap', initSlashMenus);

const __mentionInputs = new WeakSet();
let __mentionRequestSeq = 0;

function resolveMentionRoom(textarea) {
  const room = getRoomFromTarget(textarea);
  if (!room) return getActiveComposerRoom('pm') || 'pm';
  if (getRoomKind(room) !== 'pm') {
    return getActiveComposerRoom('pm') || room;
  }
  return room;
}

function getMentionContext(textarea) {
  if (!textarea) return null;
  const value = textarea.value || '';
  const caret = typeof textarea.selectionStart === 'number' ? textarea.selectionStart : value.length;
  let idx = caret - 1;
  const allowed = /[A-Za-z0-9_./-]/;
  while (idx >= 0) {
    const ch = value[idx];
    if (ch === '@') {
      if (idx > 0) {
        const prev = value[idx - 1];
        if (/[A-Za-z0-9_]/.test(prev)) return null;
      }
      return { start: idx, end: caret, query: value.slice(idx + 1, caret) };
    }
    if (ch === '\n' || ch === '\r') return null;
    if (!allowed.test(ch)) return null;
    idx -= 1;
  }
  return null;
}

function hideMentionMenu(state) {
  if (!state) return;
  state.visible = false;
  state.matches = [];
  state.context = null;
  if (state.menu) {
    state.menu.hidden = true;
    state.menu.innerHTML = '';
  }
}

function scoreMentionCandidate(candidate, query) {
  const hay = (candidate || '').toLowerCase();
  const needle = (query || '').toLowerCase();
  if (!needle) return 1000 - candidate.length;
  if (hay.includes(needle)) {
    return 800 - hay.indexOf(needle) * 2 - candidate.length * 0.1;
  }
  const tokens = needle.split(/[\s/]+/).filter(Boolean);
  if (!tokens.length) return 600 - candidate.length;
  let score = 0;
  for (const token of tokens) {
    const pos = hay.indexOf(token);
    if (pos === -1) return -1;
    score += 200 - pos;
  }
  return score - candidate.length;
}

function buildMentionMatches(indexData, query, limit = 8) {
  if (!indexData || !Array.isArray(indexData.files)) return [];
  const alias = indexData.alias || '';
  const matches = [];
  for (const path of indexData.files) {
    const score = scoreMentionCandidate(path, query);
    if (score < 0) continue;
    matches.push({
      path,
      alias,
      full: alias ? `${alias}/${path}` : path,
      score,
    });
  }
  matches.sort((a, b) => b.score - a.score);
  return matches.slice(0, limit);
}

function buildMentionMatchesMulti(indexList, query, perIndexLimit = 8, totalLimit = 8) {
  const all = [];
  (indexList || []).forEach((idx) => {
    all.push(...buildMentionMatches(idx, query, perIndexLimit));
  });
  // De-duplicate by alias/path combo
  const seen = new Set();
  const deduped = [];
  for (const m of all.sort((a, b) => b.score - a.score)) {
    const key = `${m.alias}::${m.path}`;
    if (seen.has(key)) continue;
    seen.add(key);
    deduped.push(m);
    if (deduped.length >= totalLimit) break;
  }
  return deduped;
}

function renderMentionMenu(state) {
  if (!state || !state.menu) return;
  state.menu.innerHTML = '';
  state.matches.forEach((match, idx) => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'mention-menu-item';
    if (idx === state.activeIndex) btn.classList.add('active');
    btn.dataset.mentionIndex = String(idx);
    const title = document.createElement('div');
    title.className = 'mention-path';
    title.textContent = match.path;
    const meta = document.createElement('div');
    meta.className = 'mention-meta';
    meta.textContent = match.alias ? `@${match.alias}` : 'Repo file';
    btn.append(title, meta);
    state.menu.appendChild(btn);
  });
  state.menu.hidden = state.matches.length === 0;
  state.visible = state.matches.length > 0;
}

function applyMentionSelection(state, match) {
  if (!state || !match || !state.context) return;
  const textarea = state.textarea;
  const value = textarea.value || '';
  const before = value.slice(0, state.context.start);
  const after = value.slice(state.context.end);
  const insertion = `@${match.full}`;
  const nextValue = `${before}${insertion}${after}`;
  textarea.value = nextValue;
  const caret = before.length + insertion.length;
  requestAnimationFrame(() => {
    textarea.setSelectionRange(caret, caret);
    textarea.focus();
  });
  hideMentionMenu(state);
}

function moveMentionSelection(state, delta) {
  if (!state || !state.visible || !state.matches.length) return;
  const total = state.matches.length;
  state.activeIndex = (state.activeIndex + delta + total) % total;
  const buttons = state.menu.querySelectorAll('.mention-menu-item');
  buttons.forEach((btn, idx) => {
    if (idx === state.activeIndex) btn.classList.add('active');
    else btn.classList.remove('active');
  });
}

function updateMentionMenuState(state) {
  if (!state) return;
  const ctx = getMentionContext(state.textarea);
  if (!ctx) {
    hideMentionMenu(state);
    return;
  }
  state.context = ctx;
  const requestId = ++__mentionRequestSeq;
  state.pendingRequest = requestId;
  const room = resolveMentionRoom(state.textarea);
  const base = window.currentFilesBase || '.';
  const isPm = getRoomKind(room) === 'pm';
  const tasks = [requestFilesIndex(base, room)];
  if (isPm) tasks.push(requestPmWorkspaceIndex(room));
  Promise.all(tasks)
    .then((indices) => {
      if (state.pendingRequest !== requestId) return;
      const matches = isPm
        ? buildMentionMatchesMulti(indices, ctx.query, 8, 8)
        : buildMentionMatches(indices[0], ctx.query);
      if (!matches.length) { hideMentionMenu(state); return; }
      state.matches = matches;
      state.activeIndex = 0;
      renderMentionMenu(state);
    })
    .catch(() => { if (state.pendingRequest === requestId) hideMentionMenu(state); });
}

function setupMentionInput(textarea) {
  if (!textarea || __mentionInputs.has(textarea)) return;
  const root = textarea.closest('[data-mention-root]');
  if (!root) return;
  const menu = root.querySelector('[data-mention-menu]');
  if (!menu) return;
  const state = {
    textarea,
    menu,
    visible: false,
    matches: [],
    activeIndex: 0,
    context: null,
    pendingRequest: 0,
  };
  menu.addEventListener('mousedown', (event) => {
    const item = event.target.closest('[data-mention-index]');
    if (!item) return;
    event.preventDefault();
    const idx = Number(item.getAttribute('data-mention-index'));
    const match = state.matches[idx];
    if (match) applyMentionSelection(state, match);
  });
  textarea.addEventListener('input', () => updateMentionMenuState(state));
  textarea.addEventListener('click', () => updateMentionMenuState(state));
  textarea.addEventListener('mouseup', () => setTimeout(() => updateMentionMenuState(state), 0));
  textarea.addEventListener('keyup', (event) => {
    if (['ArrowLeft','ArrowRight','ArrowUp','ArrowDown','Home','End'].includes(event.key)) {
      updateMentionMenuState(state);
    }
  });
  textarea.addEventListener('blur', () => setTimeout(() => hideMentionMenu(state), 120));
  textarea.addEventListener('keydown', (event) => {
    if (!state.visible) return;
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      moveMentionSelection(state, 1);
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      moveMentionSelection(state, -1);
    } else if (event.key === 'Tab' || event.key === 'Enter') {
      if (event.key === 'Enter' && event.shiftKey) return;
      event.preventDefault();
      const match = state.matches[state.activeIndex];
      if (match) applyMentionSelection(state, match);
    } else if (event.key === 'Escape') {
      event.preventDefault();
      hideMentionMenu(state);
    }
  });
  __mentionInputs.add(textarea);
}

function initMentionMenus() {
  document.querySelectorAll('textarea[data-mention-input]').forEach((textarea) => setupMentionInput(textarea));
}

if (document.readyState === 'loading') {
document.addEventListener('DOMContentLoaded', initMentionMenus);
} else {
  initMentionMenus();
}
document.body.addEventListener('htmx:afterSwap', initMentionMenus);

document.body.addEventListener('agents-refresh', (event) => {
  const includeArchived = Boolean(document.getElementById('toggle-archived')?.checked);
  refreshAgentsList(includeArchived);
  try { refreshFilesDropdown(); } catch {}
  const detail = (event && event.detail) || {};
  const created = Array.isArray(detail.created) ? detail.created : [];
  if (created.length) {
    const names = created.map((c) => c.room || c.label || 'dev').join(', ');
    showToast(`Added ${created.length} DEV agent${created.length > 1 ? 's' : ''}: ${names}`);
  }
});

// First-run overlay controller
window.addEventListener('DOMContentLoaded', () => {
  const overlay = document.getElementById('first-run-overlay');
  const toggleBtn = document.getElementById('first-run-toggle');
  if (!overlay || !toggleBtn) return;

  const PREF_KEY = 'necronomicon.firstRun.enabled';
  const SESSION_KEY = 'necronomicon.firstRun.dismissed';

  const isEnabled = () => localStorage.getItem(PREF_KEY) !== 'false';
  const setEnabled = (value) => localStorage.setItem(PREF_KEY, value ? 'true' : 'false');
  const isSessionDismissed = () => sessionStorage.getItem(SESSION_KEY) === 'true';
  const snoozeSession = () => sessionStorage.setItem(SESSION_KEY, 'true');
  const resetSessionSnooze = () => sessionStorage.removeItem(SESSION_KEY);

  const setVisible = (visible) => {
    overlay.classList.toggle('is-visible', visible);
    overlay.setAttribute('aria-hidden', visible ? 'false' : 'true');
    toggleBtn.setAttribute('aria-pressed', visible ? 'true' : 'false');
  };

  const showOverlay = (manual = false) => {
    if (manual) resetSessionSnooze();
    setVisible(true);
  };

  const hideOverlay = () => {
    setVisible(false);
  };

  const maybeShowOnLoad = () => {
    if (isEnabled() && !isSessionDismissed()) {
      showOverlay();
    } else {
      hideOverlay();
    }
  };

  overlay.addEventListener('click', (event) => {
    const btn = event.target.closest('[data-first-run-action]');
    if (!btn) return;
    const action = btn.getAttribute('data-first-run-action');
    if (action === 'accept-disable') {
      setEnabled(false);
      snoozeSession();
      hideOverlay();
      showToast('First run guide disabled. Use “First Run” to reopen.');
    } else if (action === 'accept-keep') {
      setEnabled(true);
      snoozeSession();
      hideOverlay();
      showToast('Guide will return on the next launch.');
    }
  });

  toggleBtn.addEventListener('click', () => {
    if (overlay.classList.contains('is-visible')) return;
    showOverlay(true);
  });

  const clearSessionFlag = () => resetSessionSnooze();
  window.addEventListener('beforeunload', clearSessionFlag);
  window.addEventListener('pagehide', clearSessionFlag);

  maybeShowOnLoad();
});
