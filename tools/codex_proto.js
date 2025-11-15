#!/usr/bin/env node
import { spawn } from 'node:child_process';
import readline from 'node:readline';

const bin = (process.env.CODEX_BIN || 'codex').trim() || 'codex';
const args = ['proto'];

console.log(`[codex-proto] launching: ${bin} ${args.join(' ')}`);
console.log('[codex-proto] proto expects JSON messages on stdin. Type /quit to exit.');
const child = spawn(bin, args, {
  stdio: ['pipe', 'pipe', 'inherit'],
  env: process.env,
});

child.stdout.setEncoding('utf8');
child.stdout.on('data', (chunk) => {
  process.stdout.write(chunk);
});

child.on('close', (code, signal) => {
  const msg = signal ? `signal ${signal}` : `code ${code}`;
  console.log(`\n[codex-proto] exited with ${msg}`);
  if (signal === 'SIGINT') {
    process.exit(0);
  } else {
    process.exitCode = code ?? 0;
  }
});

const rl = readline.createInterface({
  input: process.stdin,
  output: process.stdout,
});

rl.on('line', (line) => {
  if (child.killed) return;
  if (line.trim().toLowerCase() === '/quit') {
    rl.close();
    child.kill('SIGINT');
    return;
  }
  child.stdin.write(line + '\n');
});

rl.on('close', () => {
  if (!child.killed) {
    child.stdin.end();
  }
});

process.on('SIGINT', () => {
  rl.close();
  if (!child.killed) child.kill('SIGINT');
});
