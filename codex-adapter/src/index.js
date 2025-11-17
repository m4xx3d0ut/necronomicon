import express from 'express';
import cors from 'cors';
import { Codex } from '@openai/codex-sdk';
import path from 'node:path';
import { createRequire } from 'node:module';
import fs from 'node:fs';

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

const app = express();
app.use(cors());
app.use(express.json({ limit: '2mb' }));

const codex = new Codex({
  apiKey: process.env.OPENAI_API_KEY || process.env.CODEX_API_KEY || undefined,
  baseUrl: process.env.CODEX_BASE_URL || undefined,
  // Allow overriding the bundled binary via env (useful when installing codex via NVM or a custom path)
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
    OPENAI_API_KEY: redact(process.env.OPENAI_API_KEY),
    CODEX_API_KEY: redact(process.env.CODEX_API_KEY),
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

function sanitizeWorkspace(raw) {
  if (!raw) return undefined;
  const abs = path.isAbsolute(raw) ? path.resolve(raw) : path.resolve(REPO_ROOT, raw);
  if (!abs.startsWith(REPO_ROOT)) {
    throw new Error(`workspace ${raw} escapes repo root`);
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

  res.setHeader('Content-Type', 'text/event-stream');
  res.setHeader('Cache-Control', 'no-cache');
  res.setHeader('Connection', 'keep-alive');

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
});

app.post('/codex/message', async (req, res) => {
  const { message, threadId, options = {} } = req.body || {};
  if (!message || typeof message !== 'string' || !message.trim()) {
    return res.status(422).json({ error: 'message required' });
  }
  let thread;
  try {
    const threadOptions = threadOptionsFromRequest({ ...(options || {}), ...req.body });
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
});

app.listen(PORT, () => {
  console.log(`[codex-adapter] listening on :${PORT} (workspace root ${REPO_ROOT})`);
});
