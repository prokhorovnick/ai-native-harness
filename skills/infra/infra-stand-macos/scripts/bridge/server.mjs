#!/usr/bin/env node
// MCP bridge for the macOS test VM (<product>-vm-macos in CloudCore/OpenStack).
//
// OpenCode starts this process over stdio. Tools:
//   vm_status, vm_start, vm_stop, vm_keepalive,
//   run, files, upload, download,
//   screenshot, click, type, key, scroll, app.
//
// Config:  ~/.config/manage-macos/config.json  (non-secret)
// Secrets: ~/.config/manage-macos/secrets.json (0600: os_username, os_password, os_project_id,
//          os_auth_url, os_region, tester_password)
import { Server } from '@modelcontextprotocol/sdk/server/index.js';
import { StdioServerTransport } from '@modelcontextprotocol/sdk/server/stdio.js';
import { CallToolRequestSchema, ListToolsRequestSchema } from '@modelcontextprotocol/sdk/types.js';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createOpenStack } from './lib/openstack.mjs';
import { createSsh } from './lib/ssh.mjs';
import { createVnc } from './lib/vnc.mjs';
import { createGuard } from './lib/guard.mjs';

const CONFIG_DIR = process.env.MANAGE_MACOS_CONFIG_DIR || path.join(os.homedir(), '.config', 'manage-macos');
const LOG_LEVEL = (process.env.MANAGE_MACOS_LOG_LEVEL || 'info').toLowerCase();
const config = JSON.parse(fs.readFileSync(path.join(CONFIG_DIR, 'config.json'), 'utf8'));
const secrets = JSON.parse(fs.readFileSync(path.join(CONFIG_DIR, 'secrets.json'), 'utf8'));
// Файл известных хостов по умолчанию лежит рядом с конфигурацией: без него ssh писал бы в файл «undefined».
config.ssh = config.ssh || {};
if (!config.ssh.known_hosts) config.ssh.known_hosts = path.join(CONFIG_DIR, 'known_hosts');
const TOOL_TIMEOUT_MS = Number(config.tool_timeout_ms || 3600000);

function log(...a) {
  process.stderr.write(`[manage-macos ${new Date().toISOString()}] ${a.join(' ')}\n`);
}
function logDebug(...a) {
  if (LOG_LEVEL === 'debug') log(...a);
}

const openstack = createOpenStack({ config, secrets });
const ssh = createSsh({ config });
const vnc = createVnc({ config, secrets });
const guard = createGuard({ config, secrets, openstack, ssh, vnc });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const shQuote = (v) => "'" + String(v).replace(/'/g, "'\\''") + "'";
const truncate64k = (s) => Buffer.from(String(s ?? '')).subarray(0, 65536).toString('utf8');

function textResult(text, isError = false) {
  return { content: [{ type: 'text', text: String(text) }], ...(isError ? { isError: true } : {}) };
}
function jsonResult(obj, isError = false) {
  return textResult(JSON.stringify(obj), isError);
}
function intValue(v, def, min, max) {
  const n = v === undefined || v === null ? def : Number(v);
  if (!Number.isFinite(n)) return def;
  let x = Math.trunc(n);
  if (min !== undefined) x = Math.max(min, x);
  if (max !== undefined) x = Math.min(max, x);
  return x;
}

const BRIDGE_TOOLS = [
  {
    name: 'vm_status',
    description: 'State of the macOS test VM: OpenStack status, IP, SSH/VNC readiness, console user tester, idle shutdown setting. Read-only; does not power the VM on.',
    inputSchema: { type: 'object', properties: {}, additionalProperties: false },
  },
  {
    name: 'vm_start',
    description: 'Power the macOS test VM on (if needed), wait for ACTIVE and SSH, and sign in tester on the console via VNC if needed.',
    inputSchema: { type: 'object', properties: {}, additionalProperties: false },
  },
  {
    name: 'vm_stop',
    description: 'Power the macOS test VM off now: graceful shutdown over SSH, otherwise OpenStack stop. The VM also shuts down after idle_minutes of inactivity.',
    inputSchema: { type: 'object', properties: {}, additionalProperties: false },
  },
  {
    name: 'vm_keepalive',
    description: 'Touch /var/tmp/manage-macos/keepalive inside macOS so idle-shutdown does not power the VM off for idle_minutes.',
    inputSchema: { type: 'object', properties: {}, additionalProperties: false },
  },
  {
    name: 'run',
    description: 'Run a command as tester in /bin/zsh (through manage-macos-run when keepalive=true). Returns exit_code, stdout, stderr (each up to 64 KB) and duration_ms.',
    inputSchema: {
      type: 'object',
      properties: {
        command: { type: 'string' },
        timeout_seconds: { type: 'integer', minimum: 1, maximum: 3600, default: 120 },
        cwd: { type: 'string' },
        keepalive: { type: 'boolean', default: true },
      },
      required: ['command'],
      additionalProperties: false,
    },
  },
  {
    name: 'files',
    description: 'Work with text files on the macOS VM: action list|read|write|mkdir|remove|search.',
    inputSchema: {
      type: 'object',
      properties: {
        action: { type: 'string', enum: ['list', 'read', 'write', 'mkdir', 'remove', 'search'] },
        path: { type: 'string' },
        content: { type: 'string' },
        pattern: { type: 'string' },
        max_bytes: { type: 'integer', minimum: 1, default: 1048576 },
      },
      required: ['action', 'path'],
      additionalProperties: false,
    },
  },
  {
    name: 'upload',
    description: 'Copy a local file from the office to the macOS VM via scp.',
    inputSchema: {
      type: 'object',
      properties: { local_path: { type: 'string' }, remote_path: { type: 'string' } },
      required: ['local_path', 'remote_path'],
      additionalProperties: false,
    },
  },
  {
    name: 'download',
    description: 'Copy a file from the macOS VM to the office via scp.',
    inputSchema: {
      type: 'object',
      properties: { remote_path: { type: 'string' }, local_path: { type: 'string' } },
      required: ['remote_path', 'local_path'],
      additionalProperties: false,
    },
  },
  {
    name: 'screenshot',
    description: 'Capture the macOS screen via VNC; optionally save a PNG file in the office.',
    inputSchema: {
      type: 'object',
      properties: { path: { type: 'string' } },
      additionalProperties: false,
    },
  },
  {
    name: 'click',
    description: 'Click at screen coordinates via VNC.',
    inputSchema: {
      type: 'object',
      properties: {
        x: { type: 'integer' },
        y: { type: 'integer' },
        button: { type: 'string', enum: ['left', 'right', 'middle'], default: 'left' },
        clicks: { type: 'integer', enum: [1, 2], default: 1 },
      },
      required: ['x', 'y'],
      additionalProperties: false,
    },
  },
  {
    name: 'type',
    description: 'Type text on the macOS keyboard via VNC.',
    inputSchema: {
      type: 'object',
      properties: { text: { type: 'string' } },
      required: ['text'],
      additionalProperties: false,
    },
  },
  {
    name: 'key',
    description: 'Press a key or key combination via VNC (for example enter, escape, tab, cmd+c, ctrl+shift+3).',
    inputSchema: {
      type: 'object',
      properties: { key: { type: 'string' } },
      required: ['key'],
      additionalProperties: false,
    },
  },
  {
    name: 'scroll',
    description: 'Scroll the mouse wheel at coordinates via VNC.',
    inputSchema: {
      type: 'object',
      properties: {
        x: { type: 'integer' },
        y: { type: 'integer' },
        direction: { type: 'string', enum: ['up', 'down', 'left', 'right'] },
        amount: { type: 'integer', minimum: 1, default: 1 },
      },
      required: ['x', 'y', 'direction'],
      additionalProperties: false,
    },
  },
  {
    name: 'app',
    description: 'Open or quit an application on macOS, or list running applications.',
    inputSchema: {
      type: 'object',
      properties: {
        action: { type: 'string', enum: ['open', 'quit', 'list'] },
        name: { type: 'string' },
        args: { type: 'array', items: { type: 'string' } },
      },
      required: ['action'],
      additionalProperties: false,
    },
  },
];

async function toolVmStatus() {
  const srv = await openstack.getServer();
  const status = srv.status;
  let sshReady = false;
  let vncReady = false;
  let consoleUser = null;
  let idleMinutes = config.idle_minutes ?? null;
  if (status === 'ACTIVE') {
    sshReady = await guard.checkSshReady(6000);
    vncReady = await guard.checkVncReady(3000);
    if (sshReady) {
      consoleUser = await guard.getConsoleUser();
      idleMinutes = await guard.readIdleMinutes();
    }
  }
  return jsonResult({
    name: config.name,
    server_id: config.server_id,
    status,
    ip: config.ip,
    ssh_ready: sshReady,
    vnc_ready: vncReady,
    console_user: consoleUser,
    idle_shutdown_minutes: idleMinutes,
  });
}

async function toolVmStart() {
  try {
    const res = await guard.ensureReady({ needScreen: false });
    return jsonResult({
      status: res.server.status,
      ip: config.ip,
      ssh_ready: true,
      vnc_ready: res.vnc_ready,
      console_user: res.console_user,
      started: res.started,
    });
  } catch (e) {
    const d = e.details || {};
    let status = d.status;
    if (!status) {
      try { status = (await openstack.getServer()).status; } catch { /* ignore */ }
    }
    return jsonResult({
      status: status ?? null,
      ip: config.ip,
      ssh_ready: false,
      vnc_ready: !!d.vnc_ready,
      console_user: null,
      started: !!d.started,
      error: e?.message || String(e),
    }, true);
  }
}

async function toolVmStop() {
  const srv = await openstack.getServer();
  if (srv.status === 'SHUTOFF') {
    return jsonResult({ status: 'SHUTOFF', graceful: true });
  }
  let graceful = false;
  try {
    const r = await ssh.run('sudo /sbin/shutdown -h now', { timeoutMs: 15000, useWrapper: false });
    graceful = r.code === 0;
  } catch (e) {
    log('graceful stop failed:', e?.message || e);
  }
  let st = srv.status;
  if (graceful) {
    const deadline = Date.now() + 120000;
    while (Date.now() < deadline) {
      await sleep(2000);
      st = (await openstack.getServer()).status;
      if (st === 'SHUTOFF') break;
    }
  }
  if (st !== 'SHUTOFF') {
    await openstack.serverAction('os-stop');
    const deadline = Date.now() + 120000;
    while (Date.now() < deadline) {
      await sleep(2000);
      st = (await openstack.getServer()).status;
      if (st === 'SHUTOFF') break;
    }
  }
  return jsonResult({ status: st, graceful });
}

async function toolVmKeepalive() {
  await guard.ensureReady();
  const keepalivePath = config.paths?.keepalive || '/var/tmp/manage-macos/keepalive';
  const script = `mkdir -p "$(dirname ${shQuote(keepalivePath)})"\ndate -u +%Y-%m-%dT%H:%M:%SZ > ${shQuote(keepalivePath)}\n`;
  const r = await ssh.run(script, { timeoutMs: 20000, useWrapper: false });
  if (r.code !== 0) throw new Error(`vm_keepalive failed: ${(r.stderr || r.stdout).slice(0, 400)}`);
  const until = new Date(Date.now() + Number(config.idle_minutes || 30) * 60000).toISOString();
  return textResult(`keepalive touched; VM stays on until ${until} (idle_minutes=${config.idle_minutes || 30})`);
}

async function toolRun(args) {
  await guard.ensureReady();
  const command = args.command;
  if (typeof command !== 'string' || !command.length) throw new Error('run: command is required');
  const timeoutSec = intValue(args.timeout_seconds, 120, 1, 3600);
  const keepalive = args.keepalive !== false;
  const cwd = args.cwd ? String(args.cwd) : null;
  if (LOG_LEVEL === 'debug') logDebug('run command:', command);
  const r = await ssh.run(command, { timeoutMs: timeoutSec * 1000, cwd, useWrapper: keepalive });
  return jsonResult({
    exit_code: r.timedOut ? 124 : r.code,
    stdout: truncate64k(r.stdout),
    stderr: truncate64k(r.stderr + (r.timedOut ? `\ncommand timed out after ${timeoutSec}s` : '')),
    duration_ms: r.durationMs,
  });
}

async function toolFiles(args) {
  await guard.ensureReady();
  const action = args.action;
  const p = args.path;
  if (!p) throw new Error('files: path is required');
  let script;
  if (action === 'list') {
    script = `ls -la ${shQuote(p)}`;
  } else if (action === 'read') {
    const maxBytes = intValue(args.max_bytes, 1048576, 1, 100 * 1024 * 1024);
    script = `head -c ${maxBytes} ${shQuote(p)}`;
  } else if (action === 'write') {
    const content = args.content === undefined ? '' : String(args.content);
    const b64 = Buffer.from(content, 'utf8').toString('base64');
    script = `mkdir -p "$(dirname ${shQuote(p)})"\nprintf %s ${shQuote(b64)} | base64 -D > ${shQuote(p)}\n`;
  } else if (action === 'mkdir') {
    script = `mkdir -p ${shQuote(p)}`;
  } else if (action === 'remove') {
    if (p === '/' || p === '') throw new Error('files: refusing to remove root path');
    script = `rm -rf ${shQuote(p)}`;
  } else if (action === 'search') {
    if (!args.pattern) throw new Error('files search: pattern is required');
    script = `set +e\ngrep -R -n -E -e ${shQuote(args.pattern)} ${shQuote(p)} 2>/dev/null\nexit 0\n`;
  } else {
    throw new Error(`files: unknown action ${action}`);
  }
  const r = await ssh.run(script, { timeoutMs: 120000, useWrapper: false });
  if (r.code !== 0) throw new Error(`files ${action} failed: ${(r.stderr || r.stdout).slice(0, 500)}`);
  if (action === 'search') {
    const lines = r.stdout ? r.stdout.split('\n').filter(Boolean).length : 0;
    return textResult(`found ${lines} matches${r.stdout ? '\n' + r.stdout : ''}`);
  }
  if (action === 'read') return textResult(r.stdout);
  if (action === 'write') return textResult(`written ${Buffer.byteLength(args.content === undefined ? '' : String(args.content), 'utf8')} bytes to ${p}`);
  return textResult(r.stdout || `ok: ${action} ${p}`);
}

async function toolUpload(args) {
  await guard.ensureReady();
  if (!args.local_path || !args.remote_path) throw new Error('upload: local_path and remote_path are required');
  const bytes = await ssh.scpUpload(args.local_path, args.remote_path);
  return jsonResult({ bytes, remote_path: args.remote_path });
}

async function toolDownload(args) {
  await guard.ensureReady();
  if (!args.remote_path || !args.local_path) throw new Error('download: remote_path and local_path are required');
  const bytes = await ssh.scpDownload(args.remote_path, args.local_path);
  return jsonResult({ bytes, local_path: args.local_path });
}

async function toolScreenshot(args) {
  await guard.ensureReady({ needScreen: true });
  const outPath = args.path ? path.resolve(String(args.path)) : null;
  const shot = await vnc.screenshot(outPath);
  const content = [{ type: 'image', data: shot.buffer.toString('base64'), mimeType: 'image/png' }];
  content.push({ type: 'text', text: JSON.stringify({ width: shot.width, height: shot.height, ...(outPath ? { path: outPath, bytes: shot.bytes } : {}) }) });
  return { content };
}

async function toolClick(args) {
  await guard.ensureReady({ needScreen: true });
  const x = intValue(args.x, 0);
  const y = intValue(args.y, 0);
  const button = args.button || 'left';
  const clicks = args.clicks === 2 ? 2 : 1;
  const r = await vnc.click(x, y, button, clicks);
  return textResult(`clicked ${r.x},${r.y} ${r.button} x${r.clicks}`);
}

async function toolType(args) {
  await guard.ensureReady({ needScreen: true });
  if (typeof args.text !== 'string') throw new Error('type: text is required');
  const n = await vnc.typeText(args.text);
  return textResult(`typed ${n} characters`);
}

async function toolKey(args) {
  await guard.ensureReady({ needScreen: true });
  if (!args.key) throw new Error('key: key is required');
  const k = await vnc.key(String(args.key));
  return textResult(`pressed ${k}`);
}

async function toolScroll(args) {
  await guard.ensureReady({ needScreen: true });
  const x = intValue(args.x, 0);
  const y = intValue(args.y, 0);
  const direction = args.direction;
  if (!direction) throw new Error('scroll: direction is required');
  const amount = intValue(args.amount, 1, 1, 10000);
  const r = await vnc.scroll(x, y, direction, amount);
  return textResult(`scrolled ${r.direction} x${r.amount} at ${r.x},${r.y}`);
}

async function toolApp(args) {
  await guard.ensureReady();
  const action = args.action;
  if (action === 'open') {
    const name = args.name;
    if (!name) throw new Error('app open: name is required');
    let cmd;
    const isPath = name.includes('/') || name.startsWith('~');
    const isBundleId = /^[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$/.test(name);
    if (isPath) cmd = `open ${shQuote(name)}`;
    else if (isBundleId) cmd = `open -b ${shQuote(name)}`;
    else cmd = `open -a ${shQuote(name)}`;
    if (Array.isArray(args.args) && args.args.length) cmd += ' ' + args.args.map(shQuote).join(' ');
    const r = await ssh.run(cmd, { timeoutMs: 60000, useWrapper: false });
    if (r.code !== 0) throw new Error(`app open failed: ${(r.stderr || r.stdout).slice(0, 400)}`);
    return jsonResult({ action: 'open', name, args: args.args || [] });
  }
  if (action === 'quit') {
    const name = args.name;
    if (!name) throw new Error('app quit: name is required');
    const r = await ssh.run(`pkill -x ${shQuote(name)}`, { timeoutMs: 30000, useWrapper: false });
    if (r.code !== 0) throw new Error(`app quit failed: ${(r.stderr || r.stdout).slice(0, 400)}`);
    return jsonResult({ action: 'quit', name });
  }
  if (action === 'list') {
    const r = await ssh.run('lsappinfo list', { timeoutMs: 30000, useWrapper: false });
    if (r.code !== 0) throw new Error(`app list failed: ${(r.stderr || r.stdout).slice(0, 400)}`);
    return jsonResult({ action: 'list', output: r.stdout });
  }
  throw new Error(`app: unknown action ${action}`);
}

async function handleTool(name, args) {
  switch (name) {
    case 'vm_status': return await toolVmStatus();
    case 'vm_start': return await toolVmStart();
    case 'vm_stop': return await toolVmStop();
    case 'vm_keepalive': return await toolVmKeepalive();
    case 'run': return await toolRun(args);
    case 'files': return await toolFiles(args);
    case 'upload': return await toolUpload(args);
    case 'download': return await toolDownload(args);
    case 'screenshot': return await toolScreenshot(args);
    case 'click': return await toolClick(args);
    case 'type': return await toolType(args);
    case 'key': return await toolKey(args);
    case 'scroll': return await toolScroll(args);
    case 'app': return await toolApp(args);
    default: throw new Error(`unknown tool: ${name}`);
  }
}

const server = new Server(
  { name: 'manage-macos', version: '0.1.0' },
  {
    capabilities: { tools: {} },
    instructions:
      `macOS test VM "${config.name}" (${config.ip}). Tools: vm_status, vm_start, vm_stop, vm_keepalive, run, files, upload, download, screenshot, click, type, key, scroll, app. Both: every tool except vm_status powers the VM on if it is off. The VM shuts itself down after ${config.idle_minutes || 30} minutes without activity. Known blocker: keyboard/VNC/SSH are unavailable until the macOS machine is fully set up.`,
  },
);

server.setRequestHandler(ListToolsRequestSchema, async () => ({ tools: BRIDGE_TOOLS }));

server.setRequestHandler(CallToolRequestSchema, async (req) => {
  const name = req.params.name;
  const args = req.params.arguments || {};
  const started = Date.now();
  try {
    const res = await Promise.race([
      handleTool(name, args),
      new Promise((_, reject) => setTimeout(() => reject(new Error(`tool timeout after ${TOOL_TIMEOUT_MS}ms`)), TOOL_TIMEOUT_MS)),
    ]);
    log('tool', name, 'duration_ms=' + (Date.now() - started), res.isError ? 'error' : 'ok');
    return res;
  } catch (e) {
    log('tool', name, 'duration_ms=' + (Date.now() - started), 'error:', e?.message || e);
    return textResult(`macos tool "${name}" failed: ${e?.message || e}`, true);
  }
});

const transport = new StdioServerTransport();
await server.connect(transport);
log('bridge started; vm=', config.name, config.ip, 'server_id=', config.server_id);

process.on('SIGTERM', async () => { try { await vnc.close(); } catch { /* ignore */ } process.exit(0); });
process.on('SIGINT', async () => { try { await vnc.close(); } catch { /* ignore */ } process.exit(0); });
