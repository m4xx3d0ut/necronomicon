import http from 'node:http';

const PORT = process.env.PORT || 8787;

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

const server = http.createServer((req, res) => {
  const url = new URL(req.url, `http://${req.headers.host}`);

  // Health
  if (req.method === 'GET' && url.pathname === '/health') {
    return json(res, 200, { status: 'ok' });
  }

  // Start task (stub)
  if (req.method === 'POST' && url.pathname === '/codex/tasks') {
    let buf = '';
    req.on('data', chunk => (buf += chunk));
    req.on('end', () => {
      const id = Math.random().toString(36).slice(2, 10);
      json(res, 200, { id });
    });
    return;
  }

  // Stream events (stub)
  if (req.method === 'GET' && url.pathname.startsWith('/codex/events/')) {
    res.writeHead(200, {
      'content-type': 'text/event-stream',
      'cache-control': 'no-cache',
      'connection': 'keep-alive',
      'x-accel-buffering': 'no'
    });
    sendSse(res, { type: 'hello', id: url.pathname.split('/').pop() });
    const timer = setInterval(() => sendSse(res, { type: 'ping' }), 15000);
    req.on('close', () => clearInterval(timer));
    return;
  }

  json(res, 404, { error: 'not found' });
});

server.listen(PORT, () => {
  console.log(`[codex-adapter] listening on :${PORT}`);
});

