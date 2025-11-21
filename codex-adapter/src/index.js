import express from 'express';
import cors from 'cors';
import { Codex } from '@openai/codex-sdk';
import path from 'node:path';
import { createRequire } from 'node:module';
import fs from 'node:fs';
import { spawn } from 'node:child_process';

const require = createRequire(import.meta.url);
const pkg = require('../package.json');

const PORT = Number(
  process.env.CODEX_ADAPTER_PORT ||
    process.env.CODEX_PORT ||
    process.env.PORT ||
    8787,
);
const REPO_ROOT = path.resolve(process.env.REPO_ROOT || process.cwd());
const DEFAULT_SANDBOX_MODE =
  (process.env.CODEX_SANDBOX_MODE || 'workspace-write').trim() || 'workspace-write';
const DEFAULT_APPROVAL =
  (process.env.CODEX_APPROVAL_POLICY || 'on-request').trim() || 'on-request';
const NETWORK_ENABLED = ['1', 'true', 'on'].includes(
  String(process.env.CODEX_NETWORK_ACCESS || '').toLowerCase(),
);
const DEFAULT_MODEL = (process.env.CODEX_DEFAULT_MODEL || 'gpt-5-codex').trim();

const DEBUG = ['1', 'true', 'on'].includes(String(process.env.CODEX_ADAPTER_DEBUG || process.env.DEBUG || '').toLowerCase());
const FORCE_CLI = ['1', 'true', 'on'].includes(String(process.env.CODEX_FORCE_CLI || '').toLowerCase());
const DEFAULT_RUST_LOG =
  process.env.RUST_LOG ||
  'rmcp=trace,codex_rmcp_client=trace,codex_core::mcp_connection_manager=trace';

const app = express();
app.use(cors());
app.use(express.json({ limit: '2mb' }));

// Prefer device auth (auth.json) by default. Ensure child CLI and SDK
// see CODEX_AUTH_JSON/CODEX_HOME. Only use an HTTP apiKey when explicitly
// opted in via CODEX_USE_API_KEY=1.

function resolveAuthJsonPath() {
  try {
    const explicit = (process.env.CODEX_AUTH_JSON || '').trim();
    const home = (process.env.CODEX_HOME || path.join(process.env.HOME || '', '.codex')).trim();
    const candidate = explicit || (home ? path.join(home, 'auth.json') : '');
    if (!candidate) return undefined;
    return fs.existsSync(candidate) ? candidate : undefined;
  } catch (_err) {
    return undefined;
  }
}

function readApiKeyFromAuth() {
  try {
    const candidate = resolveAuthJsonPath();
    if (!candidate) return undefined;
    const text = fs.readFileSync(candidate, 'utf8');
    const data = JSON.parse(text);
    const key =
      data?.OPENAI_API_KEY ||
      data?.openai_api_key ||
      data?.openaiApiKey ||
      data?.api_key ||
      data?.apiKey ||
      '';
    return key || undefined;
  } catch (_err) {
    return undefined;
  }
}

// If auth.json exists, export its path for the CLI and expose OPENAI_API_KEY
// to the child process, but do not pass apiKey option to the SDK (keeps CLI mode).
const authJsonPath = resolveAuthJsonPath();
if (authJsonPath && !process.env.CODEX_AUTH_JSON) {
  process.env.CODEX_AUTH_JSON = authJsonPath;
}
if (authJsonPath && !process.env.CODEX_TOKEN_PATH) {
  process.env.CODEX_TOKEN_PATH = authJsonPath;
}
const keyFromAuth = readApiKeyFromAuth();
if (!process.env.OPENAI_API_KEY && keyFromAuth) {
  process.env.OPENAI_API_KEY = keyFromAuth;
}

const useApiKey = ['1', 'true', 'on'].includes(
  String(process.env.CODEX_USE_API_KEY || '').toLowerCase(),
);
const resolvedApiKey = useApiKey
  ? process.env.CODEX_API_KEY || process.env.OPENAI_API_KEY || undefined
  : undefined;

// Always instantiate the SDK so device-auth users get rich streamed events.
// If resolvedApiKey is undefined, the bundled CLI will use auth.json tokens.
const codex = new Codex({
  apiKey: resolvedApiKey,
  baseUrl: process.env.CODEX_BASE_URL || undefined,
  codexPathOverride: process.env.CODEX_BIN || undefined,
});

function snapshotEnv() {
  const redact = (value) => (value ? '[set]' : '[unset]');
  return {
    CODEX_HOME: process.env.CODEX_HOME || '(unset)',
    CODEX_BIN: process.env.CODEX_BIN || '(sdk default)',
    CODEX_FLAGS: process.env.CODEX_FLAGS || '(unset)',
    CODEX_ALLOWED_ROOTS: process.env.CODEX_ALLOWED_ROOTS || '(unset)',
    CODEX_TOKEN_PATH: process.env.CODEX_TOKEN_PATH || '(cli default)',
    CODEX_NETWORK_ACCESS: process.env.CODEX_NETWORK_ACCESS || '(unset)',
    CODEX_BASE_URL: process.env.CODEX_BASE_URL || '(unset)',
    CODEX_SANDBOX_MODE: process.env.CODEX_SANDBOX_MODE || DEFAULT_SANDBOX_MODE,
    CODEX_APPROVAL_POLICY: process.env.CODEX_APPROVAL_POLICY || DEFAULT_APPROVAL,
    CODEX_USE_API_KEY: process.env.CODEX_USE_API_KEY || '0',
    CODEX_AUTH_JSON: process.env.CODEX_AUTH_JSON || '(unset)',
    OPENAI_API_KEY: redact(process.env.OPENAI_API_KEY),
    CODEX_API_KEY: redact(process.env.CODEX_API_KEY),
    AUTH_MODE: resolvedApiKey ? 'http' : 'device',
  };
}

debugLog('adapter environment', snapshotEnv());
if (codex?.exec?.executablePath) {
  debugLog('codex binary path', codex.exec.executablePath);
}

// Optional hardening: enforce using a system CLI (not the vendored binary)
const ENFORCE_SYSTEM = ['1', 'true', 'on'].includes(String(process.env.CODEX_ENFORCE_SYSTEM || '').toLowerCase());
if (ENFORCE_SYSTEM) {
  const resolved = codex?.exec?.executablePath || '';
  const isVendored = resolved.includes('/node_modules/@openai/codex-sdk/vendor/');
  const userBin = (process.env.CODEX_BIN || '').trim();
  if (!userBin) {
    console.error('[codex-adapter] CODEX_ENFORCE_SYSTEM=1 but CODEX_BIN is unset');
    process.exit(2);
  }
  try {
    // Fail fast if the configured path doesn’t exist or isn’t executable
    fs.accessSync(userBin, fs.constants.X_OK);
  } catch (err) {
    console.error('[codex-adapter] CODEX_BIN is not executable:', userBin);
    process.exit(2);
  }
  if (isVendored) {
    console.error('[codex-adapter] CODEX_ENFORCE_SYSTEM=1 but SDK selected vendored binary:', resolved);
    console.error('[codex-adapter] Set CODEX_BIN to your system codex CLI path.');
    process.exit(2);
  }
}

function debugLog(...args) {
  if (!DEBUG) return;
  console.log('[codex-adapter]', ...args);
}

function sendEvent(res, payload) {
  res.write(`data:${JSON.stringify(payload)}\n\n`);
}

function mapExecEvent(res, evt) {
  if (!evt || typeof evt !== 'object') return;
  switch (evt.type) {
    case 'thread.started':
      if (evt.thread_id) {
        sendEvent(res, { type: 'thread', threadId: evt.thread_id });
      }
      break;
    case 'turn.started':
      sendEvent(res, { type: 'log', text: 'turn started' });
      break;
    case 'turn.completed':
      sendEvent(res, { type: 'usage', usage: evt.usage });
      break;
    case 'turn.failed':
      sendEvent(res, { type: 'error', text: evt.error?.message || 'codex turn failed' });
      break;
    case 'item.started':
    case 'item.updated':
    case 'item.completed':
      emitItem(res, evt.item);
      break;
    case 'error':
      sendEvent(res, { type: 'error', text: evt.message || 'codex error' });
      break;
    default:
      debugLog('unhandled exec event', evt.type, evt);
      break;
  }
}

function runCodexExecStream({ message, threadId, workspace, res }) {
  const bin = (process.env.CODEX_BIN || 'codex').trim() || 'codex';
  const args = buildGoldenExecArgs({ message, threadId, workspace });

  const options = {
    cwd: workspace || REPO_ROOT,
    env: buildGoldenEnv(workspace),
  };

  debugLog('spawning codex exec', { bin, args, cwd: options.cwd });
  const child = spawn(bin, args, options);
  let currentThread = threadId || null;

  child.stdout.setEncoding('utf8');
  child.stdout.on('data', (chunk) => {
    chunk
      .split(/\r?\n/)
      .filter(Boolean)
      .forEach((line) => {
        try {
          const evt = JSON.parse(line);
          if (evt.type === 'thread.started' && evt.thread_id) {
            currentThread = evt.thread_id;
          }
          mapExecEvent(res, evt);
        } catch (_err) {
          sendEvent(res, { type: 'log', text: line });
        }
      });
  });

  child.stderr.setEncoding('utf8');
  child.stderr.on('data', (chunk) => {
    chunk
      .split(/\r?\n/)
      .filter(Boolean)
      .forEach((line) => sendEvent(res, { type: 'error', text: line }));
  });

  child.on('close', (code) => {
    if (code !== 0) {
      sendEvent(res, { type: 'error', text: `codex exited with code ${code}` });
    }
    sendEvent(res, { type: 'done', threadId: currentThread });
    res.end();
  });

  child.on('error', (err) => {
    sendEvent(res, { type: 'error', text: err.message || 'codex spawn error' });
    sendEvent(res, { type: 'done', threadId: currentThread });
    res.end();
  });
}

function ensureDir(p) {
  try {
    fs.mkdirSync(p, { recursive: true });
  } catch (_err) {
    // best effort
  }
}

function sanitizeWorkspace(raw) {
  if (!raw) return undefined;
  const abs = path.isAbsolute(raw) ? path.resolve(raw) : path.resolve(REPO_ROOT, raw);
  if (!abs.startsWith(REPO_ROOT)) {
    throw new Error(`workspace ${raw} escapes repo root`);
  }
  if (!fs.existsSync(abs)) {
    ensureDir(abs);
  }
  return abs;
}

function threadOptionsFromRequest(body) {
  const workspace = sanitizeWorkspace(body?.workspace || body?.cwd || body?.path);
  const sandbox = (body?.sandboxMode || body?.sandbox_mode || DEFAULT_SANDBOX_MODE).trim();
  const options = {
    workingDirectory: workspace,
    sandboxMode: sandbox,
    approvalPolicy: body?.approvalPolicy || DEFAULT_APPROVAL,
    model: body?.model || DEFAULT_MODEL,
    networkAccessEnabled: body?.networkAccessEnabled ?? NETWORK_ENABLED,
  };
  debugLog('thread options resolved', {
    sandboxMode: options.sandboxMode,
    approvalPolicy: options.approvalPolicy,
    workingDirectory: options.workingDirectory,
    model: options.model,
    networkAccessEnabled: options.networkAccessEnabled,
  });
  return options;
}

function emitItem(res, item) {
  if (!item) return;
  switch (item.type) {
    case 'agent_message':
      if (item.text) {
        const payload = { type: 'agent_message', text: item.text };
        if (item.id) payload.itemId = item.id;
        if (item.status) payload.status = item.status;
        sendEvent(res, payload);
      }
      break;
    case 'reasoning':
      if (item.text) {
        const payload = { type: 'reasoning', text: item.text };
        if (item.id) payload.itemId = item.id;
        if (item.status) payload.status = item.status;
        sendEvent(res, payload);
      }
      break;
    case 'command_execution': {
      const payload = {
        type: 'command_execution',
        command: item.command || '',
        output: item.aggregated_output || '',
        status: item.status || 'in_progress',
      };
      if (item.id) payload.itemId = item.id;
      sendEvent(res, payload);
      break;
    }
    case 'file_change': {
      const summary = (item.changes || [])
        .map((change) => `${change.kind}: ${change.path}`)
        .join(', ');
      sendEvent(res, { type: 'log', text: `file change (${item.status || 'pending'}): ${summary}` });
      break;
    }
    case 'error':
      sendEvent(res, { type: 'error', text: item.message || 'codex error' });
      break;
    default:
      break;
  }
}

app.get('/health', (_req, res) => {
  res.json({ status: 'ok', ts: new Date().toISOString(), repo: REPO_ROOT });
});

app.get('/codex/version', (_req, res) => {
  res.json({ version: pkg.version || 'unknown' });
});

// Report the resolved CLI path so the backend can detect mismatches
app.get('/codex/info', (_req, res) => {
  res.json({
    executablePath: codex?.exec?.executablePath || null,
    enforceSystem: ENFORCE_SYSTEM,
  });
});

app.post('/codex/message/stream', async (req, res) => {
  const { message, threadId, options = {} } = req.body || {};
  if (!message || typeof message !== 'string' || !message.trim()) {
    return res.status(422).json({ error: 'message required' });
  }
  res.setHeader('Content-Type', 'text/event-stream');
  res.setHeader('Cache-Control', 'no-cache');
  res.setHeader('Connection', 'keep-alive');

  if (!FORCE_CLI) {
    let thread;
    try {
      const threadOptions = threadOptionsFromRequest({ ...(options || {}), ...req.body });
      debugLog('creating thread', {
        threadId,
        sandboxMode: threadOptions.sandboxMode,
        workingDirectory: threadOptions.workingDirectory,
        model: threadOptions.model,
      });
      thread = threadId
        ? codex.resumeThread(threadId, threadOptions)
        : codex.startThread(threadOptions);
    } catch (err) {
      debugLog('thread setup failed', err);
      return res.status(400).json({ error: 'workspace_error', message: err?.message || String(err) });
    }

    try {
      const { events } = await thread.runStreamed(message, {});
      for await (const event of events) {
        debugLog('event', event.type, event);
        switch (event.type) {
          case 'thread.started':
            if (event.thread_id) {
              sendEvent(res, { type: 'thread', threadId: event.thread_id });
            }
            break;
          case 'turn.started':
            sendEvent(res, { type: 'log', text: 'turn started' });
            break;
          case 'turn.completed':
            sendEvent(res, { type: 'usage', usage: event.usage });
            break;
          case 'turn.failed':
            sendEvent(res, { type: 'error', text: event.error?.message || 'codex turn failed' });
            break;
          case 'item.completed':
            emitItem(res, event.item);
            break;
          case 'item.updated':
          case 'item.started':
            emitItem(res, event.item);
            break;
          case 'error':
            sendEvent(res, { type: 'error', text: event.message || 'codex error' });
            break;
          default:
            debugLog('unhandled event type', event.type);
            break;
        }
      }
      sendEvent(res, { type: 'done', threadId: thread.id || threadId || null });
      res.end();
    } catch (err) {
      debugLog('stream error', err);
      sendEvent(res, {
        type: 'error',
        text: err?.message || 'codex adapter error',
      });
      sendEvent(res, { type: 'done', threadId: thread?.id || threadId || null });
      res.end();
    }

    return;
  }

  // CLI JSON streaming (device auth)
  const threadOptions = threadOptionsFromRequest({ ...(options || {}), ...req.body });
  runCodexExecStream({
    message,
    threadId,
    workspace: threadOptions.workingDirectory,
    res,
  });
});

app.post('/codex/message', async (req, res) => {
  const { message, threadId, options = {} } = req.body || {};
  if (!message || typeof message !== 'string' || !message.trim()) {
    return res.status(422).json({ error: 'message required' });
  }
  const threadOptions = threadOptionsFromRequest({ ...(options || {}), ...req.body });

  if (!FORCE_CLI) {
    let thread;
    try {
      thread = threadId
        ? codex.resumeThread(threadId, threadOptions)
        : codex.startThread(threadOptions);
    } catch (err) {
      return res.status(400).json({ error: 'workspace_error', message: err?.message || String(err) });
    }

    try {
      const result = await thread.run(message, {});
      res.json({
        threadId: thread.id,
        result,
      });
    } catch (err) {
      res.status(500).json({ error: 'codex_error', message: err?.message || String(err) });
    }

    return;
  }

  // CLI JSON (non-stream): collect agent_message from codex exec
  const bin = (process.env.CODEX_BIN || 'codex').trim() || 'codex';
  const args = buildGoldenExecArgs({
    message,
    threadId,
    workspace: threadOptions.workingDirectory || REPO_ROOT,
  });

  const child = spawn(bin, args, {
    cwd: threadOptions.workingDirectory || REPO_ROOT,
    env: buildGoldenEnv(threadOptions.workingDirectory || REPO_ROOT),
  });
  let stdout = '';
  let stderr = '';
  let lastAgentMessage = '';
  let finalThread = threadId || null;

  child.stdout.setEncoding('utf8');
  child.stdout.on('data', (c) => {
    stdout += c;
    c
      .split(/\r?\n/)
      .filter(Boolean)
      .forEach((line) => {
        try {
          const evt = JSON.parse(line);
          if (evt.type === 'thread.started' && evt.thread_id) {
            finalThread = evt.thread_id;
          }
          if (evt.type === 'item.completed' && evt.item?.type === 'agent_message' && evt.item?.text) {
            lastAgentMessage = evt.item.text;
          }
        } catch (_err) {
          /* ignore non-JSON */
        }
      });
  });
  child.stderr.setEncoding('utf8');
  child.stderr.on('data', (c) => (stderr += c));
  child.on('close', (code) => {
    if (code !== 0) {
      res.status(500).json({ error: 'codex_cli_error', message: stderr.trim() || `codex exited ${code}` });
    } else {
      res.json({ threadId: finalThread, result: lastAgentMessage || stdout.trim() });
    }
  });
  child.on('error', (err) => {
    res.status(500).json({ error: 'codex_spawn_error', message: err?.message || 'spawn error' });
  });
});

app.listen(PORT, () => {
console.log(`[codex-adapter] listening on :${PORT} (workspace root ${REPO_ROOT})`);
});

// ---------------------------
// Golden codex exec helpers
// ---------------------------

function detectPythonBin() {
  const envPy = (process.env.PYTHON_BIN || '').trim();
  if (envPy) return envPy;
  const venvPy = path.join(REPO_ROOT, '.venv', 'bin', 'python3');
  if (fs.existsSync(venvPy)) return venvPy;
  return 'python3';
}

function goldenConfigs(workspacePath) {
  const ws = workspacePath ? path.resolve(workspacePath) : REPO_ROOT;
  const pythonBin = detectPythonBin();
  const serverPath = path.join(REPO_ROOT, 'tools', 'task_registry_mcp_server.py');
  const apiBase = (process.env.TASK_REGISTRY_API_BASE || 'http://localhost:8800').trim();
  const logDefault = path.join(REPO_ROOT, 'var', 'logs', 'task_registry_mcp.log');
  const logPath = path.resolve(process.env.TASK_REGISTRY_MCP_LOG || logDefault);
  ensureDir(path.dirname(logPath));

  return [
    'model="gpt-5-codex"',
    'model_reasoning_effort="medium"',
    `projects."${ws}".trust_level="trusted"`,
    `projects."${ws}".network_access=true`,
    `mcp_servers.task_registry.command="${pythonBin}"`,
    `mcp_servers.task_registry.args=["${serverPath}"]`,
    `mcp_servers.task_registry.cwd="${REPO_ROOT}"`,
    'mcp_servers.task_registry.startup_timeout_sec=30',
    `mcp_servers.task_registry.env.TASK_REGISTRY_API_BASE="${apiBase}"`,
    'mcp_servers.task_registry.env.TASK_REGISTRY_MCP_DEBUG="1"',
    'mcp_servers.task_registry.env.TASK_REGISTRY_MCP_RAW="1"',
    `mcp_servers.task_registry.env.TASK_REGISTRY_MCP_LOG="${logPath}"`,
  ];
}

function buildGoldenExecArgs({ message, threadId, workspace }) {
  const args = ['exec', '--json', '--sandbox', 'danger-full-access'];
  goldenConfigs(workspace).forEach((kv) => {
    args.push('-c', kv);
  });
  if (threadId) {
    args.push('resume', threadId, message);
  } else {
    args.push(message);
  }
  return args;
}

function buildGoldenEnv(workspace) {
  const env = { ...process.env };
  if (!env.CODEX_HOME) {
    const home = process.env.HOME || '';
    env.CODEX_HOME = home ? path.join(home, '.codex') : REPO_ROOT;
  }
  env.RUST_LOG = env.RUST_LOG || DEFAULT_RUST_LOG;
  return env;
}
