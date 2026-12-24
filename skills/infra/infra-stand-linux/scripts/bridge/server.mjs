#!/usr/bin/env node
// MCP bridge for the Linux desktop test VM (<product>-vm-linux in CloudCore/OpenStack).
//
// Tools: vm_status, vm_start, vm_stop, vm_keepalive,
//        run, files, upload, download,
//        screenshot, screen_info, click, move, drag, scroll, type, key, windows,
//        app, logs.
//
// Config:  ~/.config/manage-linux/config.json  (non-secret)
// Secrets: ~/.config/manage-linux/secrets.json (0600: os_username, os_password, os_project_id,
//          os_auth_url, os_region)
import { Server } from '@modelcontextprotocol/sdk/server/index.js';
import { StdioServerTransport } from '@modelcontextprotocol/sdk/server/stdio.js';
import { CallToolRequestSchema, ListToolsRequestSchema } from '@modelcontextprotocol/sdk/types.js';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createOpenStack } from './lib/openstack.mjs';
import { createSsh } from './lib/ssh.mjs';
import { createX11 } from './lib/x11.mjs';
import { createGuard } from './lib/guard.mjs';
import { clamp, makeDeadline, sleep, truncateBytes, withTimeout } from './lib/limits.mjs';

const CONFIG_DIR = process.env.MANAGE_LINUX_CONFIG_DIR || path.join(os.homedir(), '.config', 'manage-linux');
const LOG_LEVEL = (process.env.MANAGE_LINUX_LOG_LEVEL || 'info').toLowerCase();
const config = JSON.parse(fs.readFileSync(path.join(CONFIG_DIR, 'config.json'), 'utf8'));
const secrets = JSON.parse(fs.readFileSync(path.join(CONFIG_DIR, 'secrets.json'), 'utf8'));

const TOOL_TIMEOUT_MS = Number(config.tool_timeout_ms || 180000);
const CALL_DEADLINE_MS = Number(config.call_deadline_ms || 540000);

function log(...a) {
  process.stderr.write(`[manage-linux ${new Date().toISOString()}] ${a.join(' ')}\n`);
}
function logDebug(...a) {
  if (LOG_LEVEL === 'debug') log(...a);
}
function shQuote(v) {
  return "'" + String(v).replace(/'/g, "'\\''") + "'";
}
function expandHome(p) {
  if (!p) return p;
  if (p === '~') return os.homedir();
  if (p.startsWith('~/')) return path.join(os.homedir(), p.slice(2));
  return p;
}
function textResult(text, isError = false) {
  return { content: [{ type: 'text', text: String(text) }], ...(isError ? { isError: true } : {}) };
}
function jsonResult(obj, isError = false) {
  return textResult(JSON.stringify(obj), isError);
}
function intValue(v, def, min, max) {
  if (v === undefined || v === null || v === '') return def;
  const n = Number(v);
  if (!Number.isFinite(n)) return def;
  return clamp(Math.trunc(n), min, max);
}

const openstack = createOpenStack({ config, secrets });
const ssh = createSsh({ config });
const x11 = createX11({ ssh });
const guard = createGuard({ config, openstack, ssh });

const TOOLS = [
  {
    name: 'vm_status',
    description: 'State of the Linux test VM: OpenStack status, IP, SSH/X readiness, idle shutdown setting, uptime. Read-only; does NOT power the VM on.',
    inputSchema: { type: 'object', properties: {}, additionalProperties: false },
  },
  {
    name: 'vm_start',
    description: 'Power the Linux test VM on if needed and wait for ACTIVE, SSH and the X session.',
    inputSchema: { type: 'object', properties: {}, additionalProperties: false },
  },
  {
    name: 'vm_stop',
    description: 'Power off the Linux test VM now: graceful shutdown over SSH, fallback to OpenStack os-stop.',
    inputSchema: { type: 'object', properties: {}, additionalProperties: false },
  },
  {
    name: 'vm_keepalive',
    description: 'Touch /run/manage-linux/keepalive so idle-shutdown does not power the VM off for idle_minutes.',
    inputSchema: { type: 'object', properties: {}, additionalProperties: false },
  },
  {
    name: 'run',
    description: 'Run a shell command as tester (or root with as_root). Uses manage-linux-run when keepalive=true. Returns exit_code, stdout, stderr (each up to 64 KB), duration_ms, timed_out.',
    inputSchema: {
      type: 'object',
      properties: {
        command: { type: 'string' },
        timeout_seconds: { type: 'integer', minimum: 1, maximum: 900, default: 120 },
        cwd: { type: 'string' },
        keepalive: { type: 'boolean', default: true },
        as_root: { type: 'boolean', default: false },
      },
      required: ['command'],
      additionalProperties: false,
    },
  },
  {
    name: 'files',
    description: 'Work with text files on the Linux VM: action list|read|write|mkdir|remove|search.',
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
    description: 'Copy a local file from the office to the Linux VM via scp.',
    inputSchema: {
      type: 'object',
      properties: { local_path: { type: 'string' }, remote_path: { type: 'string' } },
      required: ['local_path', 'remote_path'],
      additionalProperties: false,
    },
  },
  {
    name: 'download',
    description: 'Copy a file from the Linux VM to the office via scp.',
    inputSchema: {
      type: 'object',
      properties: { remote_path: { type: 'string' }, local_path: { type: 'string' } },
      required: ['remote_path', 'local_path'],
      additionalProperties: false,
    },
  },
  {
    name: 'screenshot',
    description: 'Capture the root X window (maim, fallback ImageMagick import). Returns an MCP image and optional local path.',
    inputSchema: {
      type: 'object',
      properties: {
        format: { type: 'string', enum: ['png', 'jpeg'], default: 'png' },
        max_width: { type: 'integer', minimum: 16 },
        path: { type: 'string' },
      },
      additionalProperties: false,
    },
  },
  {
    name: 'screen_info',
    description: 'X display size/depth, display number, window manager and open windows.',
    inputSchema: { type: 'object', properties: {}, additionalProperties: false },
  },
  {
    name: 'click',
    description: 'Click the mouse at screen coordinates.',
    inputSchema: {
      type: 'object',
      properties: {
        x: { type: 'integer' },
        y: { type: 'integer' },
        button: { type: 'string', enum: ['left', 'right', 'middle'], default: 'left' },
        clicks: { type: 'integer', minimum: 1, maximum: 3, default: 1 },
        modifiers: { oneOf: [{ type: 'string' }, { type: 'array', items: { type: 'string' } }] },
      },
      required: ['x', 'y'],
      additionalProperties: false,
    },
  },
  {
    name: 'move',
    description: 'Move the mouse pointer without clicking.',
    inputSchema: {
      type: 'object',
      properties: { x: { type: 'integer' }, y: { type: 'integer' } },
      required: ['x', 'y'],
      additionalProperties: false,
    },
  },
  {
    name: 'drag',
    description: 'Drag the mouse from (x1,y1) to (x2,y2).',
    inputSchema: {
      type: 'object',
      properties: {
        x1: { type: 'integer' }, y1: { type: 'integer' },
        x2: { type: 'integer' }, y2: { type: 'integer' },
        button: { type: 'string', enum: ['left', 'right', 'middle'], default: 'left' },
      },
      required: ['x1', 'y1', 'x2', 'y2'],
      additionalProperties: false,
    },
  },
  {
    name: 'scroll',
    description: 'Scroll the mouse wheel at coordinates.',
    inputSchema: {
      type: 'object',
      properties: {
        x: { type: 'integer' }, y: { type: 'integer' },
        direction: { type: 'string', enum: ['up', 'down', 'left', 'right'] },
        amount: { type: 'integer', minimum: 1, maximum: 100, default: 1 },
      },
      required: ['x', 'y', 'direction'],
      additionalProperties: false,
    },
  },
  {
    name: 'type',
    description: 'Type text: keys (xdotool type) or clipboard (xclip + ctrl+v), for long text and non-Latin layouts.',
    inputSchema: {
      type: 'object',
      properties: {
        text: { type: 'string' },
        delay_ms: { type: 'integer', minimum: 0, maximum: 1000, default: 20 },
        method: { type: 'string', enum: ['keys', 'clipboard'], default: 'keys' },
      },
      required: ['text'],
      additionalProperties: false,
    },
  },
  {
    name: 'key',
    description: 'Press a key or combination (e.g. Return, Escape, ctrl+shift+t), optionally repeated.',
    inputSchema: {
      type: 'object',
      properties: {
        keys: { type: 'string' },
        repeat: { type: 'integer', minimum: 1, maximum: 100, default: 1 },
      },
      required: ['keys'],
      additionalProperties: false,
    },
  },
  {
    name: 'windows',
    description: 'Window management via wmctrl: list, focus, close, geometry.',
    inputSchema: {
      type: 'object',
      properties: {
        action: { type: 'string', enum: ['list', 'focus', 'close', 'geometry'] },
        id: { type: 'string' },
        title: { type: 'string' },
        x: { type: 'integer' }, y: { type: 'integer' },
        w: { type: 'integer' }, h: { type: 'integer' },
      },
      required: ['action'],
      additionalProperties: false,
    },
  },
  {
    name: 'app',
    description: 'Applications in the X session: launch (optionally wait for a window title regexp), list processes, kill by id or name.',
    inputSchema: {
      type: 'object',
      properties: {
        action: { type: 'string', enum: ['launch', 'list', 'kill'] },
        command: { type: 'string' },
        args: { type: 'array', items: { type: 'string' } },
        wait_for_title: { type: 'string' },
        timeout_seconds: { type: 'integer', minimum: 1, maximum: 900, default: 120 },
        id: { type: 'integer' },
        name: { type: 'string' },
      },
      required: ['action'],
      additionalProperties: false,
    },
  },
  {
    name: 'logs',
    description: 'Last lines of systemd journal: unit idle-shutdown|session|system or any unit name.',
    inputSchema: {
      type: 'object',
      properties: {
        unit: { type: 'string', default: 'idle-shutdown' },
        lines: { type: 'integer', minimum: 1, maximum: 2000, default: 200 },
      },
      additionalProperties: false,
    },
  },
];

function toolLimit(name) {
  // The hard overall deadline applies to the whole call, including wake-on-demand.
  // Per-operation limits (run/screenshot/app/upload...) are applied inside each handler
  // from the remaining budget of this deadline.
  if (name === 'vm_status') return 28000;
  return CALL_DEADLINE_MS;
}

// Marks a durable activity timestamp for the idle watchdog (fresh keepalive). Needed so a
// short bridge call made inside the shutdown grace window is still seen on the next timer tick.
async function markActivity(deadline) {
  try {
    await ssh.run('touch /run/manage-linux/keepalive 2>/dev/null || true', {
      timeoutMs: deadline.timeoutFor(5000),
      useWrapper: false,
    });
  } catch (e) {
    logDebug(`markActivity failed: ${e.message || e}`);
  }
}

async function vmStop(deadline) {
  let srv = await openstack.getServer(deadline.timeoutFor(20000));
  if (srv.status === 'SHUTOFF' || srv.status === 'STOPPED') {
    return { status: srv.status, graceful: true };
  }
  if (srv.status === 'ACTIVE') {
    try {
      await ssh.run('sudo -n systemctl poweroff', { timeoutMs: 8000, useWrapper: false });
    } catch { /* SSH drops during poweroff */ }
    const end = Date.now() + Math.min(120000, Math.max(1000, deadline.remaining() - 15000));
    while (Date.now() < end) {
      try {
        srv = await openstack.getServer(8000);
        if (srv.status === 'SHUTOFF' || srv.status === 'STOPPED') {
          return { status: srv.status, graceful: true };
        }
      } catch { /* retry */ }
      await sleep(3000);
    }
  }
  // Fallback to OpenStack stop.
  try { await openstack.serverAction('os-stop', 20000); } catch (e) { log('os-stop failed:', e.message); }
  const end2 = Date.now() + Math.min(120000, Math.max(1000, deadline.remaining() - 5000));
  while (Date.now() < end2) {
    try {
      srv = await openstack.getServer(8000);
      if (srv.status === 'SHUTOFF' || srv.status === 'STOPPED') {
        return { status: srv.status, graceful: false };
      }
    } catch { /* retry */ }
    await sleep(3000);
  }
  return { status: srv.status, graceful: false };
}

async function doRun(params, deadline) {
  const command = String(params.command ?? '');
  if (!command.trim()) throw new Error('run: пустая команда');
  const requestedSec = intValue(params.timeout_seconds, 120, 1, 900);
  const remaining = deadline.remaining() - 8000;
  if (remaining < 1000) throw new Error('run: исчерпан общий дедлайн вызова');
  const effMs = Math.min(requestedSec * 1000, remaining);
  logDebug(`run: timeout ${Math.round(effMs / 1000)}s command=${JSON.stringify(command.slice(0, 200))}`);
  const r = await ssh.run(command, {
    timeoutMs: effMs,
    cwd: params.cwd || null,
    useWrapper: params.keepalive !== false,
    asRoot: !!params.as_root,
  });
  if (r.timedOut || r.code === 124) {
    return {
      exit_code: r.code,
      stdout: truncateBytes(r.stdout),
      stderr: truncateBytes(r.stderr),
      duration_ms: r.durationMs,
      timed_out: true,
    };
  }
  if (r.code === 255) {
    const err = new Error(
      `машина выключилась во время выполнения (обрыв SSH, код 255; прошло ${Math.round(r.durationMs / 1000)}s). ` +
      'Повтор не выполняется; следующий вызов включит машину заново.',
    );
    err.isToolError = true;
    throw err;
  }
  return {
    exit_code: r.code,
    stdout: truncateBytes(r.stdout),
    stderr: truncateBytes(r.stderr),
    duration_ms: r.durationMs,
    timed_out: false,
  };
}

async function doFiles(params, deadline) {
  const action = params.action;
  const p = String(params.path ?? '');
  if (!p) throw new Error('files: не указан path');
  const q = shQuote(p);
  const timeoutMs = deadline.timeoutFor(60000);
  let script;
  if (action === 'list') {
    script = `ls -la -- ${q}`;
  } else if (action === 'read') {
    const maxBytes = intValue(params.max_bytes, 1048576, 1, 10 * 1024 * 1024);
    script = `if [ ! -r ${q} ]; then echo "file not readable: ${p.replace(/"/g, '')}" >&2; exit 2; fi; head -c ${maxBytes} -- ${q}`;
  } else if (action === 'write') {
    if (typeof params.content !== 'string') throw new Error('files write: нужен content');
    const b64 = Buffer.from(params.content, 'utf8').toString('base64');
    script = `printf '%s' ${shQuote(b64)} | base64 -d > ${q} && wc -c < ${q}`;
  } else if (action === 'mkdir') {
    script = `mkdir -p -- ${q} && echo ok`;
  } else if (action === 'remove') {
    script = `rm -rf -- ${q} && echo ok`;
  } else if (action === 'search') {
    if (!params.pattern) throw new Error('files search: нужен pattern');
    script = `grep -RIn -- ${shQuote(params.pattern)} ${q} 2>/dev/null | head -n 500; echo "__COUNT__$(grep -RIl -- ${shQuote(params.pattern)} ${q} 2>/dev/null | wc -l)"`;
  } else {
    throw new Error(`files: неизвестное действие ${action}`);
  }
  const r = await ssh.run(script, { timeoutMs, useWrapper: false });
  if (r.timedOut) throw new Error(`files ${action}: таймаут`);
  if (r.code !== 0) {
    if (action === 'search' && r.code === 1) {
      return { action, path: p, matches: [], files: 0 };
    }
    throw new Error(`files ${action}: ${(r.stderr || r.stdout || `exit ${r.code}`).slice(0, 500)}`);
  }
  if (action === 'read') {
    return { action, path: p, bytes: Buffer.byteLength(r.stdout), content: r.stdout };
  }
  if (action === 'write') {
    const bytes = Number(r.stdout.trim());
    return { action, path: p, bytes: Number.isFinite(bytes) ? bytes : Buffer.byteLength(params.content) };
  }
  if (action === 'search') {
    const marker = r.stdout.lastIndexOf('__COUNT__');
    const body = marker >= 0 ? r.stdout.slice(0, marker) : r.stdout;
    const count = marker >= 0 ? Number(r.stdout.slice(marker + 9).trim()) : 0;
    const matches = body.split('\n').filter((l) => l.trim());
    return { action, path: p, files: Number.isFinite(count) ? count : 0, matches };
  }
  return { action, path: p, output: r.stdout.trim() };
}

async function doLogs(params, deadline) {
  const unit = String(params.unit || 'idle-shutdown');
  const lines = intValue(params.lines, 200, 1, 2000);
  let script;
  if (unit === 'idle-shutdown') {
    script = `sudo -n journalctl -u manage-linux-idle-shutdown.service -n ${lines} --no-pager 2>&1`;
  } else if (unit === 'session') {
    script = `XDG_RUNTIME_DIR=/run/user/$(id -u) journalctl --user-unit manage-linux-session.service -n ${lines} --no-pager 2>&1`;
  } else if (unit === 'system') {
    script = `sudo -n journalctl -n ${lines} --no-pager 2>&1`;
  } else {
    const u = unit.includes('.') ? unit : `${unit}.service`;
    script = `sudo -n journalctl -u ${shQuote(u)} -n ${lines} --no-pager 2>&1`;
  }
  const r = await ssh.run(script, { timeoutMs: deadline.timeoutFor(30000), useWrapper: false });
  if (r.timedOut) throw new Error('logs: таймаут');
  return r.stdout.slice(0, 256 * 1024);
}

async function doApp(params, deadline) {
  const action = params.action;
  if (action === 'launch') {
    if (!params.command) throw new Error('app launch: нужен command');
    const launched = await x11.launchApp({
      command: String(params.command),
      args: Array.isArray(params.args) ? params.args.map(String) : [],
      timeoutMs: deadline.timeoutFor(20000),
    });
    if (!params.wait_for_title) return { ...launched, window: null };
    let re;
    try { re = new RegExp(params.wait_for_title, 'i'); }
    catch (e) { throw new Error(`app launch: некорректный шаблон wait_for_title: ${e.message}`); }
    const sec = intValue(params.timeout_seconds, 120, 1, 900);
    const end = Date.now() + Math.min(sec * 1000, Math.max(1000, deadline.remaining() - 4000));
    while (Date.now() < end) {
      await sleep(500);
      const wins = await x11.listWindowsRaw(deadline.timeoutFor(10000));
      const win = wins.find((w) => re.test(w.title) || re.test(w.class || ''));
      if (win) return { ...launched, window: win, waited_ms: sec * 1000 - Math.max(0, end - Date.now()) };
    }
    throw new Error(`app launch: окно по шаблону ${JSON.stringify(params.wait_for_title)} не появилось за ${sec}s (процесс запущен с pid=${launched.pid})`);
  }
  if (action === 'list') {
    return await x11.listApps({ timeoutMs: deadline.timeoutFor(20000) });
  }
  if (action === 'kill') {
    return await x11.killApp({ id: params.id, name: params.name, timeoutMs: deadline.timeoutFor(20000) });
  }
  throw new Error(`app: неизвестное действие ${action}`);
}

async function handleTool(name, params, deadline) {
  if (name === 'vm_status') {
    return jsonResult(await guard.vmStatus(28000));
  }
  if (name === 'vm_start') {
    const r = await guard.ensureReady(deadline);
    await markActivity(deadline);
    return jsonResult({
      status: 'ACTIVE',
      ip: config.ip,
      ssh_ready: r.ssh_ready,
      x_ready: r.x_ready,
      started: r.started,
      seconds: r.seconds,
    });
  }
  if (name === 'vm_stop') {
    return jsonResult(await vmStop(deadline));
  }
  if (name === 'vm_keepalive') {
    await guard.ensureReady(deadline);
    const idle = await guard.readIdleMinutes();
    const r = await ssh.run('mkdir -p /run/manage-linux && touch /run/manage-linux/keepalive', {
      timeoutMs: deadline.timeoutFor(10000), useWrapper: false,
    });
    if (r.timedOut) throw new Error('vm_keepalive: таймаут');
    if (r.code !== 0) throw new Error(`vm_keepalive: ${(r.stderr || r.stdout).slice(0, 300)}`);
    const until = new Date(Date.now() + Number(idle || config.idle_minutes || 30) * 60000).toISOString();
    return textResult(JSON.stringify({ keepalive_until: until, idle_minutes: idle }));
  }

  // All remaining tools wake the VM on demand.
  await guard.ensureReady(deadline);
  if (!(name === 'run' && params.keepalive === false)) {
    await markActivity(deadline);
  }

  if (name === 'run') return jsonResult(await doRun(params, deadline));
  if (name === 'files') return jsonResult(await doFiles(params, deadline));
  if (name === 'upload') {
    if (!params.local_path || !params.remote_path) throw new Error('upload: нужны local_path и remote_path');
    const lp = path.resolve(expandHome(String(params.local_path)));
    const bytes = await ssh.scpUpload(lp, String(params.remote_path), deadline.timeoutFor(300000));
    return jsonResult({ bytes, remote_path: String(params.remote_path) });
  }
  if (name === 'download') {
    if (!params.remote_path || !params.local_path) throw new Error('download: нужны remote_path и local_path');
    const lp = path.resolve(expandHome(String(params.local_path)));
    fs.mkdirSync(path.dirname(lp), { recursive: true });
    const bytes = await ssh.scpDownload(String(params.remote_path), lp, deadline.timeoutFor(300000));
    return jsonResult({ bytes, local_path: lp });
  }
  if (name === 'screenshot') {
    const shot = await x11.serialize(() => x11.screenshot({
      format: params.format || 'png',
      maxWidth: params.max_width || null,
      timeoutMs: deadline.timeoutFor(60000),
    }));
    let saved = null;
    if (params.path) {
      saved = path.resolve(expandHome(String(params.path)));
      fs.mkdirSync(path.dirname(saved), { recursive: true });
      fs.writeFileSync(saved, shot.buffer);
    }
    const content = [
      { type: 'image', data: shot.base64, mimeType: shot.mime },
      { type: 'text', text: JSON.stringify({ format: shot.format, width: shot.width, height: shot.height, bytes: shot.buffer.length, path: saved }) },
    ];
    return { content };
  }
  if (name === 'screen_info') {
    return jsonResult(await x11.serialize(() => x11.screenInfo(deadline.timeoutFor(30000))));
  }
  if (name === 'click') {
    return jsonResult(await x11.click({
      x: intValue(params.x, 0, -100000, 100000),
      y: intValue(params.y, 0, -100000, 100000),
      button: params.button || 'left',
      clicks: intValue(params.clicks, 1, 1, 3),
      modifiers: params.modifiers ?? null,
      timeoutMs: deadline.timeoutFor(30000),
    }));
  }
  if (name === 'move') {
    return jsonResult(await x11.move({
      x: intValue(params.x, 0, -100000, 100000),
      y: intValue(params.y, 0, -100000, 100000),
      timeoutMs: deadline.timeoutFor(30000),
    }));
  }
  if (name === 'drag') {
    return jsonResult(await x11.drag({
      x1: intValue(params.x1, 0, -100000, 100000), y1: intValue(params.y1, 0, -100000, 100000),
      x2: intValue(params.x2, 0, -100000, 100000), y2: intValue(params.y2, 0, -100000, 100000),
      button: params.button || 'left',
      timeoutMs: deadline.timeoutFor(40000),
    }));
  }
  if (name === 'scroll') {
    return jsonResult(await x11.scroll({
      x: intValue(params.x, 0, -100000, 100000),
      y: intValue(params.y, 0, -100000, 100000),
      direction: params.direction || 'down',
      amount: intValue(params.amount, 1, 1, 100),
      timeoutMs: deadline.timeoutFor(30000),
    }));
  }
  if (name === 'type') {
    if (typeof params.text !== 'string') throw new Error('type: нужен text');
    return jsonResult(await x11.type({
      text: params.text,
      delayMs: intValue(params.delay_ms, 20, 0, 1000),
      method: params.method || 'keys',
      timeoutMs: deadline.timeoutFor(120000),
    }));
  }
  if (name === 'key') {
    if (!params.keys) throw new Error('key: нужен keys');
    return jsonResult(await x11.key({
      keys: String(params.keys),
      repeat: intValue(params.repeat, 1, 1, 100),
      timeoutMs: deadline.timeoutFor(40000),
    }));
  }
  if (name === 'windows') {
    return jsonResult(await x11.windows({
      action: params.action,
      id: params.id ?? null,
      title: params.title ?? null,
      x: params.x, y: params.y, w: params.w, h: params.h,
      timeoutMs: deadline.timeoutFor(40000),
    }));
  }
  if (name === 'app') return jsonResult(await doApp(params, deadline));
  if (name === 'logs') {
    const text = await doLogs(params, deadline);
    return textResult(text);
  }
  throw new Error(`неизвестный инструмент ${name}`);
}

const server = new Server({ name: 'manage-linux', version: '0.1.0' }, { capabilities: { tools: {} } });

server.setRequestHandler(ListToolsRequestSchema, async () => ({ tools: TOOLS }));

server.setRequestHandler(CallToolRequestSchema, async (request) => {
  const name = request.params.name;
  const args = request.params.arguments || {};
  const started = Date.now();
  const limitMs = toolLimit(name, args);
  const deadline = makeDeadline(limitMs);
  try {
    log(`tool ${name} start`);
    const result = await withTimeout(
      handleTool(name, args, deadline),
      Math.max(1000, deadline.remaining() + 500),
      `общий дедлайн вызова ${name}`,
    );
    log(`tool ${name} done ${Date.now() - started}ms`);
    return result;
  } catch (e) {
    const elapsed = Math.round((Date.now() - started) / 1000);
    const msg = e && e.message ? e.message : String(e);
    log(`tool ${name} error ${Date.now() - started}ms: ${msg.slice(0, 300)}`);
    return textResult(
      `Ошибка инструмента ${name} (прошло ${elapsed}s): ${msg}. ` +
      'Проверьте состояние: linux_vm_status, linux_logs unit=idle-shutdown, консоль в Horizon.',
      true,
    );
  }
});

const transport = new StdioServerTransport();
await server.connect(transport);
log('manage-linux bridge started');
