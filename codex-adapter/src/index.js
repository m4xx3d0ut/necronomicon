import http from 'node:http';
import { spawn } from 'node:child_process';
import fs from 'node:fs/promises';
import fsSync from 'node:fs';
import path from 'node:path';
import { randomUUID } from 'node:crypto';
import { EOL, homedir } from 'node:os';

const PORT = process.env.PORT || 8787;
const REPO_ROOT = process.env.REPO_ROOT || process.cwd();
const RESOLVED_ROOT = path.resolve(REPO_ROOT);
const CODEX_BIN = process.env.CODEX_BIN || 'codex';
const DEFAULT_FLAGS = (process.env.CODEX_FLAGS || '--search --full-auto').trim();
const CODEX_PRE_ARGS = DEFAULT_FLAGS ? DEFAULT_FLAGS.split(/\s+/).filter(Boolean) : [];
const EXTRA_ROOTS = (process.env.CODEX_ALLOWED_ROOTS || '')
  .split(',')
  .map((entry) => entry.trim())
  .filter(Boolean)
  .map((entry) => path.resolve(entry));
const ALLOWED_ROOTS = new Set([RESOLVED_ROOT, ...EXTRA_ROOTS]);
const HOME_DIR = typeof homedir === 'function' ? homedir() : (process.env.HOME || '');
const DEFAULT_TOKEN_PATH = process.env.CODEX_TOKEN_PATH || (HOME_DIR ? path.join(HOME_DIR, '.config/codex/token') : '');
const ALWAYS_ALLOWED_COMMANDS = ['/chat'];
let cachedHostToken;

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
  if (env.CODEX_API_KEY && env.CODEX_AUTH_TOKEN) return;
  const token = getHostToken();
  if (!token) return;
  if (!env.CODEX_API_KEY) env.CODEX_API_KEY = token;
  if (!env.CODEX_AUTH_TOKEN) env.CODEX_AUTH_TOKEN = token;
}

function getHostToken() {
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
    const proc = spawn(CODEX_BIN, argv, { cwd: resolvedWorkdir, env });
    task.proc = proc;

    proc.stdout.setEncoding('utf8');
    let stdoutBuf = '';
    const shapeEvent = (evt) => {
      try {
        if (!evt || typeof evt !== 'object') return { type: 'log', data: evt };
        if (['token', 'done', 'error', 'log', 'patch'].includes(evt.type)) return evt;
        // Tool/command phases from Codex
        const t = String(evt.type || '').toLowerCase();
        if (t.startsWith('tool_') || t.startsWith('command_') || evt.command) {
          const phase = t.endsWith('_start') ? 'start' : t.endsWith('_end') ? 'end' : 'info';
          const name = evt.tool || evt.name || 'command';
          const cmd = evt.command || evt.cmd || '';
          const summary = `[tool:${phase}] ${name}${cmd ? `: ${cmd}` : ''}`;
          return { type: 'tool', phase, name, text: summary };
        }
        // Common shapes → normalized
        if (evt.type === 'apply_patch' || evt.type === 'patch_generated') {
          const text = evt.patch || evt.diff || evt.text || '';
          return { type: 'patch', text };
        }
        if (evt.patch || evt.diff || (typeof evt.text === 'string' && evt.text.startsWith('*** Begin Patch'))) {
          return { type: 'patch', text: evt.patch || evt.diff || evt.text };
        }
        if (evt.delta || evt.token) {
          return { type: 'token', text: evt.delta || evt.token };
        }
        if (evt.stdout || evt.stderr) {
          const text = [evt.stdout, evt.stderr].filter(Boolean).join('\n');
          return { type: 'log', text };
        }
        return { type: 'log', data: evt };
      } catch (e) {
        return { type: 'log', text: String(e && e.message || e) };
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
      const allowlisted = ALWAYS_ALLOWED_COMMANDS.includes(verb);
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
