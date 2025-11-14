import http from 'node:http';
import { spawn } from 'node:child_process';
import fs from 'node:fs/promises';
import fsSync from 'node:fs';
import path from 'node:path';
import { randomUUID } from 'node:crypto';
import { EOL, homedir } from 'node:os';

const PORT =
  process.env.CODEX_ADAPTER_PORT ||
  process.env.CODEX_PORT ||
  process.env.PORT ||
  8787;
const REPO_ROOT = process.env.REPO_ROOT || process.cwd();
const RESOLVED_ROOT = path.resolve(REPO_ROOT);
const CODEX_BIN = process.env.CODEX_BIN || 'codex';
const RAW_FLAGS = (process.env.CODEX_FLAGS || '--search --full-auto').trim();
const CODEX_PRE_ARGS = RAW_FLAGS ? RAW_FLAGS.split(/\s+/).filter(Boolean) : [];
const wantsExperimental =
  process.env.CODEX_ENABLE_EXPERIMENTAL_JSON === '1' ||
  (!process.env.CODEX_DISABLE_EXPERIMENTAL_JSON && process.env.CODEX_ENABLE_EXPERIMENTAL_JSON !== '0');
if (wantsExperimental && !CODEX_PRE_ARGS.includes('--experimental-json')) {
  CODEX_PRE_ARGS.push('--experimental-json');
}
const EXTRA_ROOTS = (process.env.CODEX_ALLOWED_ROOTS || '')
  .split(',')
  .map((entry) => entry.trim())
  .filter(Boolean)
  .map((entry) => path.resolve(entry));
const ALLOWED_ROOTS = new Set([RESOLVED_ROOT, ...EXTRA_ROOTS]);
const HOME_DIR = typeof homedir === 'function' ? homedir() : (process.env.HOME || '');
const DEFAULT_TOKEN_PATH = process.env.CODEX_TOKEN_PATH || (HOME_DIR ? path.join(HOME_DIR, '.config/codex/token') : '');
const AUTH_JSON_PATH = process.env.CODEX_AUTH_JSON || (HOME_DIR ? path.join(HOME_DIR, '.codex/auth.json') : '');
const ALWAYS_ALLOWED_COMMANDS = ['/chat'];
const ADAPTER_ALLOW_ALL = ['1', 'true', 'on'].includes(
  String(process.env.ADAPTER_ALLOW_ALL || '').toLowerCase()
);
let cachedHostToken;
let cachedAuth;

const isObject = (value) => Boolean(value) && typeof value === 'object' && !Array.isArray(value);

const decodeChunk = (chunk) => {
  if (typeof chunk !== 'string' || !chunk) return '';
  try {
    return Buffer.from(chunk, 'base64').toString('utf8');
  } catch {
    return chunk;
  }
};

const coerceText = (...candidates) => {
  for (const candidate of candidates) {
    if (!candidate) continue;
    if (typeof candidate === 'string' && candidate) return candidate;
    if (isObject(candidate)) {
      if (typeof candidate.text === 'string' && candidate.text) return candidate.text;
      if (typeof candidate.message === 'string' && candidate.message) return candidate.message;
    }
  }
  return '';
};

const summarizeTokenUsage = (info = {}) => {
  if (!isObject(info)) return '';
  const total = info.total_token_usage || info.total || {};
  const last = info.last_token_usage || info.last || {};
  const fmt = (obj) => {
    const parts = [];
    if (obj.input_tokens != null) parts.push(`in ${obj.input_tokens}`);
    if (obj.cached_input_tokens != null) parts.push(`cached ${obj.cached_input_tokens}`);
    if (obj.output_tokens != null) parts.push(`out ${obj.output_tokens}`);
    if (obj.reasoning_output_tokens != null) parts.push(`reason ${obj.reasoning_output_tokens}`);
    return parts.join(', ');
  };
  const totalLine = fmt(total);
  const lastLine = fmt(last);
  if (!totalLine && !lastLine) return '';
  return [`usage: ${totalLine || 'n/a'}`, lastLine ? `last: ${lastLine}` : null]
    .filter(Boolean)
    .join(' • ');
};

const flagUnauthorized = (evt) => {
  if (!evt || typeof evt !== 'object') return evt;
  const text = typeof evt.text === 'string' ? evt.text : null;
  if (text && /401|unauthorized/i.test(text)) {
    return {
      type: 'error',
      text: 'Codex CLI rejected credentials (401). Run `codex auth login` or set CODEX_API_KEY.',
    };
  }
  return evt;
};

function isWithinAllowedRoots(target) {
  for (const root of ALLOWED_ROOTS) {
    const rel = path.relative(root, target);
    if (!rel.startsWith('..') && !path.isAbsolute(rel)) return true;
  }
  return false;
}

function resolveWorkdir(cwd) {
  if (!cwd) return RESOLVED_ROOT;
  const candidate = path.isAbsolute(cwd)
    ? path.resolve(cwd)
    : path.resolve(RESOLVED_ROOT, cwd);
  return isWithinAllowedRoots(candidate) ? candidate : RESOLVED_ROOT;
}

function ensureHostToken(env) {
  if (!env.CODEX_API_KEY) {
    const apiKey = getAuthApiKey();
    if (apiKey) env.CODEX_API_KEY = apiKey;
  }
  if (!env.CODEX_AUTH_TOKEN) {
    const bearer = getAuthAccessToken() || getLegacyToken();
    if (bearer) env.CODEX_AUTH_TOKEN = bearer;
  }
  if (!env.CODEX_API_KEY && !env.CODEX_AUTH_TOKEN) {
    const fallback = getLegacyToken();
    if (fallback) env.CODEX_AUTH_TOKEN = env.CODEX_AUTH_TOKEN || fallback;
  }
}

function hasCodexAuth(env) {
  return Boolean(env.CODEX_API_KEY || env.CODEX_AUTH_TOKEN);
}

function getAuthJson() {
  if (!AUTH_JSON_PATH) return null;
  if (cachedAuth !== undefined) return cachedAuth;
  try {
    const raw = fsSync.readFileSync(AUTH_JSON_PATH, 'utf8');
    cachedAuth = JSON.parse(raw);
  } catch {
    cachedAuth = null;
  }
  return cachedAuth;
}

function getAuthAccessToken() {
  const data = getAuthJson();
  if (!isObject(data)) return null;
  const tokens = data.tokens;
  if (isObject(tokens) && typeof tokens.access_token === 'string' && tokens.access_token.trim()) {
    return tokens.access_token.trim();
  }
  return null;
}

function getAuthApiKey() {
  const data = getAuthJson();
  if (!isObject(data)) return null;
  if (typeof data.OPENAI_API_KEY === 'string' && data.OPENAI_API_KEY.trim()) {
    return data.OPENAI_API_KEY.trim();
  }
  const tokens = data.tokens;
  if (isObject(tokens) && typeof tokens.api_key === 'string' && tokens.api_key.trim()) {
    return tokens.api_key.trim();
  }
  return null;
}

function getLegacyToken() {
  if (cachedHostToken !== undefined) return cachedHostToken;
  if (!DEFAULT_TOKEN_PATH) {
    cachedHostToken = null;
    return cachedHostToken;
  }
  try {
    const text = fsSync.readFileSync(DEFAULT_TOKEN_PATH, 'utf8').trim();
    cachedHostToken = text || null;
  } catch {
    cachedHostToken = null;
  }
  return cachedHostToken;
}

function refreshAuthCache() {
  cachedAuth = undefined;
  cachedHostToken = undefined;
}

function json(res, status, data) {
  const body = JSON.stringify(data);
  res.writeHead(status, {
    'content-type': 'application/json; charset=utf-8',
    'content-length': Buffer.byteLength(body)
  });
  res.end(body);
}

function sendSse(res, data) {
  res.write(`data: ${JSON.stringify(data)}\n\n`);
}

class TaskManager {
  constructor() {
    this.tasks = new Map(); // id -> { buffer: [], resubscribers: Set }
  }

  create({ command, cwd }) {
    const id = randomUUID();
    const buffer = [];
    const subscribers = new Set();
    const task = { id, buffer, subscribers, proc: null };
    this.tasks.set(id, task);

    const requestedWorkdir = cwd
      ? (path.isAbsolute(cwd) ? path.resolve(cwd) : path.resolve(RESOLVED_ROOT, cwd))
      : null;
    const workdir = resolveWorkdir(cwd);
    const resolvedWorkdir = path.resolve(workdir);
    try { fsSync.mkdirSync(resolvedWorkdir, { recursive: true }); } catch {}
    const push = (evt) => {
      if (!evt) return;
      buffer.push(evt);
      for (const fn of subscribers) fn(evt);
    };

    if (requestedWorkdir && requestedWorkdir !== resolvedWorkdir) {
      push({ type: 'log', text: `workdir sanitized to ${resolvedWorkdir}` });
    }

    // Offline fallback: /open <path> reads a file and streams chunks as tokens
    if (command.startsWith('/open ')) {
      const target = command.slice(6).trim();
      const abs = path.resolve(resolvedWorkdir, target);
      const within = abs === resolvedWorkdir || abs.startsWith(`${resolvedWorkdir}${path.sep}`);
      if (!within) {
        push({ type: 'error', message: 'path escapes workdir' });
        push({ type: 'done' });
        return id;
      }
      (async () => {
        try {
          const text = await fs.readFile(abs, 'utf8');
          // Stream by lines for readability
          const lines = text.split(/\r?\n/);
          for (const line of lines) {
            push({ type: 'token', text: line + '\n' });
            await new Promise((r) => setTimeout(r, 0));
          }
        } catch (err) {
          push({ type: 'error', message: String(err && err.message || err) });
        } finally {
          push({ type: 'done' });
        }
      })();
      return id;
    }

    // Offline simulated apply: /apply <unified diff or patch text>
    if (command.startsWith('/apply ') && process.env.ADAPTER_ALLOW_REAL_APPLY !== '1') {
      const patch = command.slice(7);
      (async () => {
        try {
          const lines = patch.split(/\r?\n/);
          let add = 0, del = 0, files = 0;
          for (const line of lines) {
            if (line.startsWith('***')) { /* header */ }
            if (line.startsWith('*** Add File:') || line.startsWith('*** Update File:') || line.startsWith('*** Delete File:')) files++;
            if (line.startsWith('+') && !line.startsWith('+++')) add++;
            if (line.startsWith('-') && !line.startsWith('---')) del++;
          }
          push({ type: 'patch', text: patch });
          push({ type: 'log', text: `simulate apply: ${files} files, +${add}/-${del} lines` });
        } catch (err) {
          push({ type: 'error', message: String(err && err.message || err) });
        } finally {
          push({ type: 'done' });
        }
      })();
      return id;
    }

    // Default: try Codex CLI
    const argv = [...CODEX_PRE_ARGS, 'exec', '--json', command];
    const env = { ...process.env };
    ensureHostToken(env);
    if (!hasCodexAuth(env)) {
      push({
        type: 'error',
        text: 'Codex CLI auth missing. Set CODEX_API_KEY/CODEX_AUTH_TOKEN or run `codex auth login` on the host.'
      });
      push({ type: 'done' });
      return id;
    }
    const proc = spawn(CODEX_BIN, argv, { cwd: resolvedWorkdir, env });
    task.proc = proc;

    proc.stdout.setEncoding('utf8');
    let stdoutBuf = '';
    const unwrapPayload = (evt) => {
      if (!isObject(evt)) return null;
      if (isObject(evt.msg)) return evt.msg;
      if (isObject(evt.data) && isObject(evt.data.msg)) return evt.data.msg;
      if (isObject(evt.data)) return evt.data;
      return evt;
    };

    const shapeEvent = (evt) => {
      try {
        const emit = (value) => flagUnauthorized(value);
        if (evt == null) return null;
        if (typeof evt === 'number' || typeof evt === 'boolean') return null;
        if (typeof evt !== 'object') return emit({ type: 'log', text: String(evt) });
        if (evt.type && evt.type !== 'log' && ['token', 'done', 'error', 'patch'].includes(evt.type)) {
          return emit(evt);
        }

        const payload = unwrapPayload(evt) || {};
        const rawType = payload.type || evt.type || '';
        const t = String(rawType || '').toLowerCase();

        const ensureToolEvent = () => {
          if (t.startsWith('tool_') || t.startsWith('command_') || payload.command || evt.command) {
            const phase = t.endsWith('_start') ? 'start' : t.endsWith('_end') ? 'end' : 'info';
            const name = payload.tool || payload.name || evt.tool || evt.name || 'command';
            const cmd = payload.command || evt.command || payload.cmd || '';
            const summary = `[tool:${phase}] ${name}${cmd ? `: ${cmd}` : ''}`;
            return emit({ type: 'tool', phase, name, text: summary });
          }
          return null;
        };

        const chunkLike =
          t.includes('output_delta') ||
          t.includes('response_delta') ||
          t.endsWith('.delta') ||
          typeof payload.chunk === 'string';

        if (chunkLike) {
          const chunk = decodeChunk(payload.chunk || '');
          const text = chunk || coerceText(payload.delta, payload.text, payload.message, evt.delta, evt.token);
          if (text) {
            const prefix = payload.stream === 'stderr' ? '[stderr] ' : '';
            return emit({ type: 'token', text: `${prefix}${text}` });
          }
        }

        if (t === 'agent_message' || t === 'assistant_message') {
          const text = coerceText(payload.message, payload.text);
          if (text) return emit({ type: 'token', text });
        }

        if (t === 'agent_reasoning_section_break') {
          return null;
        }

        if (t === 'agent_reasoning') {
          const text = coerceText(payload.text, payload.reasoning, payload.message);
          if (text) return emit({ type: 'log', text });
        }

        if (t === 'token_count' && payload.info) {
          const summary = summarizeTokenUsage(payload.info);
          if (summary) return emit({ type: 'log', text: summary });
        }

        if (t === 'exec_command_end') {
          if (typeof payload.exit_code === 'number' && payload.exit_code !== 0) {
            return emit({ type: 'error', text: `command exited with ${payload.exit_code}` });
          }
          return emit({ type: 'log', text: 'command finished' });
        }

        if (t === 'apply_patch' || t === 'patch_generated') {
          const text = payload.patch || payload.diff || payload.text || '';
          if (text) return emit({ type: 'patch', text });
        }

        if (payload.patch || payload.diff || (typeof payload.text === 'string' && payload.text.startsWith('*** Begin Patch'))) {
          return emit({ type: 'patch', text: payload.patch || payload.diff || payload.text });
        }

        if (payload.stdout || payload.stderr) {
          const text = [payload.stdout, payload.stderr].filter(Boolean).join('\n');
          if (text) return emit({ type: 'log', text });
        }

        if (payload.delta || payload.token) {
          const text = coerceText(payload.delta, payload.token);
          if (text) return emit({ type: 'token', text });
        }

        const toolEvt = ensureToolEvent();
        if (toolEvt) return toolEvt;

        if (payload.text || payload.message) {
          const text = coerceText(payload.text, payload.message, payload.reasoning);
          if (text) return emit({ type: 'log', text });
        }

        if (payload.data) {
          try {
            return emit({ type: 'log', text: JSON.stringify(payload.data) });
          } catch {
            return emit({ type: 'log', data: payload.data });
          }
        }

        if (evt.stdout || evt.stderr) {
          const text = [evt.stdout, evt.stderr].filter(Boolean).join('\n');
          if (text) return emit({ type: 'log', text });
        }

        if (evt.delta || evt.token) {
          const text = coerceText(evt.delta, evt.token);
          if (text) return emit({ type: 'token', text });
        }

        return emit(ensureToolEvent() || { type: 'log', data: payload });
      } catch (e) {
        return emit({ type: 'log', text: String(e && e.message || e) });
      }
    };

    proc.stdout.on('data', (chunk) => {
      stdoutBuf += chunk;
      let idx;
      while ((idx = stdoutBuf.indexOf('\n')) >= 0) {
        const line = stdoutBuf.slice(0, idx);
        stdoutBuf = stdoutBuf.slice(idx + 1);
        if (!line.trim()) continue;
        try {
          const evt = JSON.parse(line);
          push(shapeEvent(evt));
        } catch {
          push({ type: 'log', text: line });
        }
      }
    });

    proc.stderr.setEncoding('utf8');
    proc.stderr.on('data', (chunk) => {
      const lines = String(chunk).split(/\r?\n/);
      for (const line of lines) {
        if (line.trim()) push({ type: 'log', text: line });
      }
    });

    proc.on('error', (err) => {
      push({ type: 'error', message: `codex spawn failed: ${String(err.message || err)}. Set CODEX_BIN or install the CLI.` });
      push({ type: 'done' });
    });
    proc.on('exit', (code) => {
      if (code && code !== 0) push({ type: 'error', code });
      push({ type: 'done' });
    });

    return id;
  }

  subscribe(id, onEvent) {
    const task = this.tasks.get(id);
    if (!task) return null;
    for (const evt of task.buffer) onEvent(evt);
    task.subscribers.add(onEvent);
    return () => task.subscribers.delete(onEvent);
  }
}

const tasks = new TaskManager();

const server = http.createServer((req, res) => {
  const url = new URL(req.url, `http://${req.headers.host}`);

  // Health
  if (req.method === 'GET' && url.pathname === '/health') {
    return json(res, 200, { status: 'ok' });
  }

  if (req.method === 'GET' && url.pathname === '/codex/version') {
    const proc = spawn(CODEX_BIN, ['--version']);
    let out = '';
    proc.stdout.on('data', (c) => (out += String(c)));
    proc.stderr.on('data', (c) => (out += String(c)));
    proc.on('error', (e) => json(res, 500, { error: `spawn failed: ${String(e.message || e)}` }));
    proc.on('exit', (code) => {
      if (code && code !== 0) return json(res, 500, { error: out.trim() || `exit ${code}` });
      json(res, 200, { version: out.trim() || 'unknown' });
    });
    return;
  }

  if (req.method === 'POST' && url.pathname === '/codex/auth/refresh') {
    refreshAuthCache();
    res.writeHead(204);
    res.end();
    return;
  }

  // Start task
  if (req.method === 'POST' && url.pathname === '/codex/tasks') {
    let buf = '';
    req.on('data', chunk => (buf += chunk));
    req.on('end', () => {
      const body = buf ? JSON.parse(buf) : {};
      const command = String(body.command || '').trim();
      const candidateCwd = typeof body.cwd === 'string' && body.cwd.trim()
        ? body.cwd.trim()
        : (typeof body.path === 'string' ? String(body.path).trim() : '');
      const cwd = candidateCwd || '';
      if (!command) return json(res, 422, { error: 'command required' });
      if (!command.startsWith('/')) return json(res, 422, { error: 'command must start with /' });
      const verb = command.split(/\s+/, 1)[0];
      const allow = (process.env.ADAPTER_ALLOW_COMMANDS || '/open,/apply')
        .split(',').map(s => s.trim()).filter(Boolean);
      const deny = (process.env.ADAPTER_DENY_COMMANDS || '')
        .split(',').map(s => s.trim()).filter(Boolean);
      const allowlisted = ADAPTER_ALLOW_ALL || ALWAYS_ALLOWED_COMMANDS.includes(verb);
      if (!allowlisted) {
        if ((allow.length && !allow.includes(verb)) || (deny.length && deny.includes(verb))) {
          return json(res, 403, { error: `command not allowed: ${verb}` });
        }
      }
      const id = tasks.create({ command, cwd });
      json(res, 200, { id });
    });
    return;
  }

  // Stream events
  if (req.method === 'GET' && url.pathname.startsWith('/codex/events/')) {
    const id = url.pathname.split('/').pop();
    res.writeHead(200, {
      'content-type': 'text/event-stream',
      'cache-control': 'no-cache',
      'connection': 'keep-alive',
      'x-accel-buffering': 'no'
    });
    sendSse(res, { type: 'hello', id });
    const unsub = tasks.subscribe(id, (evt) => sendSse(res, evt));
    const timer = setInterval(() => res.write(`: ping${EOL}${EOL}`), 15000);
    req.on('close', () => { clearInterval(timer); unsub && unsub(); });
    return;
  }

  json(res, 404, { error: 'not found' });
});

server.listen(PORT, () => {
  console.log(`[codex-adapter] listening on :${PORT} (repo root: ${REPO_ROOT})`);
});
