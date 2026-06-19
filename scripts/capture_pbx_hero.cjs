#!/usr/bin/env node
"use strict";

const childProcess = require("node:child_process");
const fs = require("node:fs");
const http = require("node:http");
const os = require("node:os");
const path = require("node:path");
const { pathToFileURL } = require("node:url");

const ROOT = path.resolve(__dirname, "..");
const DEFAULT_OUT = path.join(
  ROOT,
  "docs",
  "assets",
  "necronomicon-pbx-web-ui.gif",
);
const FRAME_WIDTH = 1440;
const FRAME_HEIGHT = 900;
const GIF_WIDTH = 1200;
const GIF_FPS = 4;
const CARD_SECONDS = 5;
const DEMO_TOKEN = "demo-token-for-local-capture-only";

const AGENTS = [
  {
    agent_id: "codex-necronomicon",
    name: "Codex Necronomicon",
    project: "necronomicon",
    status: "working",
    effective_status: "needs_operator",
    latest_report_action_required: true,
    latest_report_status: "plan_options",
    latest_report_created_at: "2026-06-18T21:35:00Z",
    latest_report_summary: "PBX web UI refactor is ready for operator review.",
    queued_command_count: 0,
    starred: true,
    metadata: {
      pbx_mode: "report",
      tmux_pane_id: "%12",
      same_host: true,
      local_codex_host_id: "demo-host",
    },
  },
  {
    agent_id: "operator-2-fork-codex-necronomicon-136990b7",
    name: "Operator Fork",
    project: "agent-pbx-operator",
    status: "working",
    effective_status: "reviewing",
    latest_report_status: "working",
    latest_report_created_at: "2026-06-18T21:41:00Z",
    queued_command_count: 2,
    oldest_queued_command_age_seconds: 47,
    metadata: {
      pbx_mode: "report",
      tmux_pane_id: "%12",
      local_codex_host_id: "demo-host",
    },
  },
  {
    agent_id: "nohup-docs-worker",
    name: "Docs Nohup Worker",
    project: "necronomicon",
    status: "idle",
    effective_status: "queued",
    latest_report_status: "idle",
    latest_report_created_at: "2026-06-18T21:26:00Z",
    queued_command_count: 4,
    oldest_queued_command_age_seconds: 214,
    metadata: {
      pbx_mode: "nohup",
      pbx_nohup_explicit: true,
      local_codex_host_id: "remote-ci-host",
    },
  },
];

const THREADS = {
  "codex-necronomicon": [
    {
      status: "done",
      summary: "Implemented PBX-backed Starlette/HTMX panels.",
      created_at: "2026-06-18T21:12:00Z",
    },
    {
      status: "ready_for_review",
      summary: "Direct tmux delivery falls back to /v1/commands queue.",
      created_at: "2026-06-18T21:24:00Z",
    },
    {
      status: "needs_operator",
      summary: "Plan options are waiting for operator selection.",
      created_at: "2026-06-18T21:35:00Z",
    },
  ],
  "operator-2-fork-codex-necronomicon-136990b7": [
    {
      status: "working",
      summary: "Reviewing caller reports through the PBX timeline.",
      created_at: "2026-06-18T21:39:00Z",
    },
    {
      command_type: "send_input",
      summary: "Queued fallback visible for audit.",
      created_at: "2026-06-18T21:40:00Z",
    },
  ],
  "nohup-docs-worker": [
    {
      status: "queued",
      summary: "Nohup workers pick up commands through explicit polling.",
      created_at: "2026-06-18T21:26:00Z",
    },
  ],
};

const TMUX_FIXTURE = {
  panes: [
    {
      session_name: "agent-pbx",
      window_index: "0",
      pane_index: "2",
      pane_id: "%12",
      active: true,
      current_command: "codex",
      title: "necronomicon",
      cwd: "/home/demo/necronomicon",
      width: 144,
      height: 42,
      history_size: 640,
      window_name: "pbx-web-ui",
    },
  ],
  captures: {
    "%12": [
      "codex-necronomicon  report-mode fork",
      "Agent PBX: direct tmux channel active",
      "",
      "> Review the PBX campaign and keep fallback visible.",
      "",
      "Stage 6: delivery audit written",
      "Stage 7: release gate running",
    ].join("\n"),
  },
};

const CAMPAIGNS = [
  {
    campaign_id: "camp-necronomicon-pbx-ui",
    title: "Necronomicon Agent PBX Web UI",
    operator_agent_id: "operator-2",
    status: "running",
    objective:
      "Refactor Necronomicon into a PBX-first host-served operator console.",
    criteria: [
      "PBX is the source of truth",
      "Direct tmux defaults for same-host report-mode forks",
      "Queue fallback remains visible and auditable",
    ],
    assignments: [
      {
        assignment_id: "assign-refactor",
        title: "Implement PBX runtime",
        state: "complete",
        target_agent_id: "codex-necronomicon",
      },
      {
        assignment_id: "assign-docs",
        title: "Document operator usage",
        state: "complete",
        target_agent_id: "operator-2-fork-codex-necronomicon-136990b7",
      },
    ],
  },
];

const FORKS = [
  {
    operator_fork_id: "fork-necronomicon",
    fork_agent_id: "operator-2-fork-codex-necronomicon-136990b7",
    source_caller_agent_id: "codex-necronomicon",
    campaign_id: "camp-necronomicon-pbx-ui",
    status: "active",
    tmux_pane_id: "%12",
    codex_host_id: "demo-host",
    metadata: {
      pbx_mode: "report",
      tmux_pane_id: "%12",
      local_codex_host_id: "demo-host",
    },
    edges: [
      {
        edge_type: "review",
        to_fork_id: "fork-docs",
      },
    ],
  },
  {
    operator_fork_id: "fork-docs",
    fork_agent_id: "nohup-docs-worker",
    source_caller_agent_id: "operator-2-fork-codex-necronomicon-136990b7",
    campaign_id: "camp-necronomicon-pbx-ui",
    status: "queued",
    codex_host_id: "remote-ci-host",
    metadata: {
      pbx_mode: "nohup",
      pbx_nohup_explicit: true,
      local_codex_host_id: "remote-ci-host",
    },
  },
];

function parseArgs(argv) {
  const args = {
    out: DEFAULT_OUT,
    keepFrames: false,
    framesDir: "",
    python: process.env.PYTHON || path.join(ROOT, ".venv", "bin", "python"),
  };
  for (let index = 2; index < argv.length; index += 1) {
    const item = argv[index];
    if (item === "--out") {
      args.out = path.resolve(argv[++index]);
    } else if (item === "--frames-dir") {
      args.framesDir = path.resolve(argv[++index]);
    } else if (item === "--keep-frames") {
      args.keepFrames = true;
    } else if (item === "--python") {
      args.python = path.resolve(argv[++index]);
    } else if (item === "--help") {
      usage();
      process.exit(0);
    } else {
      throw new Error(`Unknown argument: ${item}`);
    }
  }
  if (!args.framesDir) {
    args.framesDir = path.join(
      os.tmpdir(),
      `necronomicon-pbx-hero-${Date.now()}`,
    );
  }
  return args;
}

function usage() {
  console.log(`Usage: node scripts/capture_pbx_hero.cjs [options]

Options:
  --out PATH          GIF path. Default: docs/assets/necronomicon-pbx-web-ui.gif
  --frames-dir PATH   Directory for temporary PNG frames.
  --keep-frames       Do not delete PNG frames after rendering.
  --python PATH       Python executable. Default: .venv/bin/python

Requires:
  - Python runtime deps for server.app:app in the selected Python.
  - A Playwright Node package, or PLAYWRIGHT_NODE_PATH pointing to it.
  - A Playwright Chromium browser, or PLAYWRIGHT_CHROMIUM_EXECUTABLE.
  - ffmpeg on PATH.
`);
}

function json(res, statusCode, payload) {
  const body = JSON.stringify(payload);
  res.writeHead(statusCode, {
    "content-type": "application/json",
    "content-length": Buffer.byteLength(body),
  });
  res.end(body);
}

function createFakePBXServer() {
  return http.createServer((req, res) => {
    const url = new URL(req.url || "/", "http://127.0.0.1");
    const pathname = url.pathname;
    if (req.method === "GET" && pathname === "/v1/agents") {
      json(res, 200, AGENTS);
      return;
    }
    const threadMatch = pathname.match(/^\/v1\/agents\/([^/]+)\/thread$/);
    if (req.method === "GET" && threadMatch) {
      const agentId = decodeURIComponent(threadMatch[1]);
      json(res, 200, THREADS[agentId] || []);
      return;
    }
    if (req.method === "GET" && pathname === "/v1/operator/campaigns") {
      json(res, 200, CAMPAIGNS);
      return;
    }
    if (req.method === "GET" && pathname === "/v1/operator/forks") {
      json(res, 200, FORKS);
      return;
    }
    if (req.method === "GET" && pathname === "/v1/joplin/status") {
      json(res, 200, {
        available: true,
        notebook: "Agent PBX Operator Notes",
      });
      return;
    }
    const prMatch = pathname.match(
      /^\/v1\/agents\/([^/]+)\/pull-requests\/([0-9]+)$/,
    );
    if (req.method === "GET" && prMatch) {
      json(res, 200, {
        agent_id: decodeURIComponent(prMatch[1]),
        number: Number(prMatch[2]),
        title: "Refactor Necronomicon for Agent PBX web UI",
        state: "open",
        checks: "pending operator review",
      });
      return;
    }
    const issueMatch = pathname.match(/^\/v1\/agents\/([^/]+)\/issues\/([0-9]+)$/);
    if (req.method === "GET" && issueMatch) {
      json(res, 200, {
        agent_id: decodeURIComponent(issueMatch[1]),
        number: Number(issueMatch[2]),
        title: "Add PBX web UI panels",
        state: "open",
      });
      return;
    }
    if (req.method === "POST" && pathname === "/v1/commands") {
      json(res, 200, { command_id: "cmd-demo-queued", status: "queued" });
      return;
    }
    if (req.method === "POST" && pathname.startsWith("/v1/operator/campaigns/")) {
      json(res, 200, { ok: true });
      return;
    }
    if (req.method === "POST" && pathname === "/v1/joplin/documents") {
      json(res, 200, { note_id: "note-demo" });
      return;
    }
    json(res, 404, { error: `No fake PBX route for ${req.method} ${pathname}` });
  });
}

function listen(server, host = "127.0.0.1", port = 0) {
  return new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(port, host, () => {
      server.off("error", reject);
      resolve(server.address());
    });
  });
}

function getFreePort() {
  const server = http.createServer();
  return listen(server).then(
    (address) =>
      new Promise((resolve, reject) => {
        server.close((error) => {
          if (error) reject(error);
          else resolve(address.port);
        });
      }),
  );
}

function requestOk(url) {
  return new Promise((resolve) => {
    const req = http.get(url, (res) => {
      res.resume();
      resolve(res.statusCode && res.statusCode >= 200 && res.statusCode < 500);
    });
    req.on("error", () => resolve(false));
    req.setTimeout(1000, () => {
      req.destroy();
      resolve(false);
    });
  });
}

async function waitForHttp(url, label) {
  const deadline = Date.now() + 15000;
  while (Date.now() < deadline) {
    if (await requestOk(url)) return;
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  throw new Error(`Timed out waiting for ${label}: ${url}`);
}

function requirePlaywright() {
  const candidates = [];
  if (process.env.PLAYWRIGHT_NODE_PATH) {
    const raw = path.resolve(process.env.PLAYWRIGHT_NODE_PATH);
    candidates.push(raw.endsWith("playwright") ? raw : path.join(raw, "playwright"));
  }
  candidates.push(path.join(ROOT, "node_modules", "playwright"));

  const npxRoot = path.join(os.homedir(), ".npm", "_npx");
  if (fs.existsSync(npxRoot)) {
    for (const entry of fs.readdirSync(npxRoot)) {
      candidates.push(path.join(npxRoot, entry, "node_modules", "playwright"));
    }
  }

  const existing = candidates
    .filter((candidate) => fs.existsSync(path.join(candidate, "package.json")))
    .sort((left, right) => {
      const lStat = fs.statSync(path.join(left, "package.json"));
      const rStat = fs.statSync(path.join(right, "package.json"));
      return rStat.mtimeMs - lStat.mtimeMs;
    });

  for (const candidate of existing) {
    try {
      return require(candidate);
    } catch (error) {
      console.warn(`Could not load Playwright from ${candidate}: ${error.message}`);
    }
  }

  throw new Error(
    "Playwright Node package not found. Run `npm install --save-dev playwright` " +
      "or set PLAYWRIGHT_NODE_PATH to an existing node_modules/playwright path.",
  );
}

function findChromiumExecutable() {
  if (process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE) {
    return process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE;
  }
  const browserRoot = path.join(os.homedir(), ".cache", "ms-playwright");
  if (!fs.existsSync(browserRoot)) return "";
  const candidates = [];
  for (const entry of fs.readdirSync(browserRoot)) {
    const executable = path.join(
      browserRoot,
      entry,
      "chrome-linux64",
      "chrome",
    );
    if (entry.startsWith("chromium-") && fs.existsSync(executable)) {
      candidates.push({ entry, executable });
    }
  }
  candidates.sort((left, right) => right.entry.localeCompare(left.entry));
  return candidates[0]?.executable || "";
}

function run(command, args, options = {}) {
  const result = childProcess.spawnSync(command, args, {
    cwd: ROOT,
    encoding: "utf8",
    ...options,
  });
  if (result.status !== 0) {
    throw new Error(
      `${command} ${args.join(" ")} failed with status ${result.status}\n` +
        `${result.stdout || ""}${result.stderr || ""}`,
    );
  }
  return result;
}

async function captureFrame(page, framesDir, frame) {
  const file = path.join(framesDir, `frame-${String(frame).padStart(3, "0")}.png`);
  await page.screenshot({ path: file, fullPage: false });
  return file;
}

async function replaceFragment(page, selector, url, options = {}) {
  await page.evaluate(
    async ({ selector: targetSelector, url: targetUrl, method, body }) => {
      const response = await fetch(targetUrl, {
        method: method || "GET",
        headers: body
          ? { "content-type": "application/x-www-form-urlencoded" }
          : undefined,
        body,
      });
      const html = await response.text();
      const target = document.querySelector(targetSelector);
      if (!target) throw new Error(`Missing target ${targetSelector}`);
      target.innerHTML = html;
    },
    { selector, url, ...options },
  );
}

async function loadThread(page, agentId) {
  await replaceFragment(
    page,
    "#thread-panel",
    `/ui/thread/${encodeURIComponent(agentId)}`,
  );
  await replaceFragment(
    page,
    `#tmux-panel-${agentId}`,
    `/ui/tmux/${encodeURIComponent(agentId)}`,
  );
}

async function runCapture(args) {
  fs.mkdirSync(path.dirname(args.out), { recursive: true });
  fs.mkdirSync(args.framesDir, { recursive: true });

  const pbxServer = createFakePBXServer();
  const pbxAddress = await listen(pbxServer);
  const appPort = await getFreePort();
  const appUrl = `http://127.0.0.1:${appPort}`;
  const pbxUrl = `http://127.0.0.1:${pbxAddress.port}`;
  const python = fs.existsSync(args.python) ? args.python : "python3";

  const app = childProcess.spawn(
    python,
    [
      "-m",
      "uvicorn",
      "server.app:app",
      "--host",
      "127.0.0.1",
      "--port",
      String(appPort),
      "--log-level",
      "warning",
    ],
    {
      cwd: ROOT,
      env: {
        ...process.env,
        PYTHONPATH: ROOT,
        AGENT_PBX_URL: pbxUrl,
        AGENT_PBX_TOKEN: DEMO_TOKEN,
        AGENT_PBX_OPERATOR_ID: "hero-web-operator",
        PBX_HOST_ID: "demo-host",
        BASIC_AUTH_USER: "",
        BASIC_AUTH_PASS: "",
        CORS_ALLOW_ORIGINS: "*",
        PBX_UI_REFRESH_SECONDS: "30",
        PBX_TMUX_REFRESH_SECONDS: "30",
        PBX_TMUX_FIXTURE_JSON: JSON.stringify(TMUX_FIXTURE),
      },
      stdio: ["ignore", "pipe", "pipe"],
    },
  );
  let appLog = "";
  app.stdout.on("data", (chunk) => {
    appLog += chunk.toString();
  });
  app.stderr.on("data", (chunk) => {
    appLog += chunk.toString();
  });

  let browser;
  try {
    await waitForHttp(`${appUrl}/health`, "Necronomicon PBX app");

    const { chromium } = requirePlaywright();
    const executablePath = findChromiumExecutable();
    browser = await chromium.launch({
      headless: true,
      executablePath: executablePath || undefined,
      args: ["--no-sandbox"],
    });
    const page = await browser.newPage({
      viewport: { width: FRAME_WIDTH, height: FRAME_HEIGHT },
      deviceScaleFactor: 1,
    });
    await page.route("https://unpkg.com/**", (route) => {
      route.fulfill({
        status: 204,
        body: "",
        headers: { "content-type": "application/javascript" },
      });
    });
    await page.goto(appUrl, { waitUntil: "domcontentloaded" });
    await page.waitForSelector(".root-grid", { timeout: 5000 });
    await page.waitForSelector("#first-run-overlay.is-visible", {
      timeout: 5000,
    });
    await page.addStyleTag({
      content: `
        body { overflow: hidden !important; }
        .messages-shell { max-height: calc(100vh - 110px); overflow: hidden; }
        textarea { resize: none !important; }
      `,
    });

    await page.waitForTimeout(250);
    await captureFrame(page, args.framesDir, 0);
    await page
      .locator('[data-first-run-action="accept-disable"]')
      .click();
    await page.waitForFunction(
      () =>
        !document
          .getElementById("first-run-overlay")
          ?.classList.contains("is-visible"),
      null,
      { timeout: 5000 },
    );

    await loadThread(page, "codex-necronomicon");
    await page.waitForTimeout(250);
    await captureFrame(page, args.framesDir, 1);

    await loadThread(page, "operator-2-fork-codex-necronomicon-136990b7");
    await page.waitForTimeout(250);
    await captureFrame(page, args.framesDir, 2);

    await loadThread(page, "codex-necronomicon");
    await page.locator("#thread-panel textarea[name='message']").fill(
      "Review the PBX campaign, prefer auto delivery, and keep fallback visible.",
    );
    await page
      .locator("#thread-panel textarea[name='notes']")
      .fill("Use direct tmux when local.");
    await page.waitForTimeout(250);
    await captureFrame(page, args.framesDir, 3);

    await page.evaluate(() => {
      document.querySelectorAll("details.collapsible").forEach((details) => {
        details.open = true;
      });
    });
    await replaceFragment(page, "#joplin-panel", "/ui/joplin");
    const contextBody = new URLSearchParams({
      agent_id: "codex-necronomicon",
      kind: "pr",
      number: "42",
    }).toString();
    await replaceFragment(page, "#pr-issue-panel", "/ui/pbx/context", {
      method: "POST",
      body: contextBody,
    });
    await page.waitForTimeout(250);
    await captureFrame(page, args.framesDir, 4);

    await loadThread(page, "nohup-docs-worker");
    await page.waitForTimeout(250);
    await captureFrame(page, args.framesDir, 5);

    const palette = path.join(args.framesDir, "palette.png");
    const framePattern = path.join(args.framesDir, "frame-%03d.png");
    run("ffmpeg", [
      "-y",
      "-framerate",
      `1/${CARD_SECONDS}`,
      "-i",
      framePattern,
      "-vf",
      `fps=${GIF_FPS},scale=${GIF_WIDTH}:-1:flags=lanczos,palettegen`,
      palette,
    ]);
    run("ffmpeg", [
      "-y",
      "-framerate",
      `1/${CARD_SECONDS}`,
      "-i",
      framePattern,
      "-i",
      palette,
      "-filter_complex",
      `fps=${GIF_FPS},scale=${GIF_WIDTH}:-1:flags=lanczos[x];[x][1:v]paletteuse=dither=bayer:bayer_scale=5`,
      args.out,
    ]);
    const stats = fs.statSync(args.out);
    console.log(`Wrote ${path.relative(ROOT, args.out)} (${stats.size} bytes)`);
    console.log(`Frames: ${args.framesDir}`);
  } finally {
    if (browser) await browser.close();
    app.kill("SIGTERM");
    await new Promise((resolve) => {
      const timer = setTimeout(resolve, 1000);
      app.once("exit", () => {
        clearTimeout(timer);
        resolve();
      });
    });
    pbxServer.close();
    if (!args.keepFrames) {
      fs.rmSync(args.framesDir, { recursive: true, force: true });
    } else {
      console.log(`Kept frames at ${pathToFileURL(args.framesDir)}`);
    }
    if (app.exitCode && app.exitCode !== 0 && app.exitCode !== null) {
      console.warn(appLog.trim());
    }
  }
}

runCapture(parseArgs(process.argv)).catch((error) => {
  console.error(error.stack || error.message);
  process.exit(1);
});
