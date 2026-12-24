#!/usr/bin/env node
// MCP bridge for the Windows test VM (e.g. <product>-vm-windows in CloudCore/OpenStack).
//
// OpenCode starts this process over stdio. It exposes:
//   - vm_status / vm_start / vm_stop / vm_keepalive  — power and state of the VM via OpenStack
//   - every tool of Windows-MCP (CursorTouch/Windows-MCP) running inside the VM,
//     proxied over streamable HTTP; calling any of them powers the VM on first (wake on demand).
//
// The VM shuts itself down after `idle_minutes` of inactivity (Windows scheduled task IdleShutdown),
// so it is normally SHUTOFF and costs nothing until the next tool call.
//
// The watchdog counts an established TCP connection to port 8000 as activity, so the bridge never
// keeps an MCP session or HTTP connection open between calls: each call opens one short session
// with `Connection: close`, performs the call and closes it. Readiness is checked over TCP only.
//
// Config:  ~/.config/manage-windows/config.json  (non-secret)
// Secrets: ~/.config/manage-windows/secrets.json (0600: os_username, os_password, os_project_id,
//          os_auth_url, mcp_auth_key, tester_password)
import { Server } from '@modelcontextprotocol/sdk/server/index.js';
import { StdioServerTransport } from '@modelcontextprotocol/sdk/server/stdio.js';
import { Client } from '@modelcontextprotocol/sdk/client/index.js';
import { StreamableHTTPClientTransport } from '@modelcontextprotocol/sdk/client/streamableHttp.js';
import { CallToolRequestSchema, ListToolsRequestSchema } from '@modelcontextprotocol/sdk/types.js';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import net from 'node:net';
import crypto from 'node:crypto';

const CONFIG_DIR = process.env.MANAGE_WINDOWS_CONFIG_DIR || path.join(os.homedir(), '.config', 'manage-windows');
const config = JSON.parse(fs.readFileSync(path.join(CONFIG_DIR, 'config.json'), 'utf8'));
const secrets = JSON.parse(fs.readFileSync(path.join(CONFIG_DIR, 'secrets.json'), 'utf8'));
const TOOLS_CACHE = path.join(CONFIG_DIR, 'tools-cache.json');

function log(...a) {
  process.stderr.write(`[manage-windows ${new Date().toISOString()}] ${a.join(' ')}\n`);
}

function clamp(n, lo, hi) {
  return Math.min(hi, Math.max(lo, n));
}

const MAX_TOOL_TIMEOUT_MS = 180000;
const configuredToolTimeout = Number(config.tool_timeout_ms) || 180000;
const TOOL_TIMEOUT_MS = clamp(configuredToolTimeout, 1000, MAX_TOOL_TIMEOUT_MS);
if (configuredToolTimeout > MAX_TOOL_TIMEOUT_MS) {
  log(`tool_timeout_ms=${configuredToolTimeout} clamped to ${MAX_TOOL_TIMEOUT_MS} (hard limit 3 minutes)`);
}
const CONNECT_TIMEOUT_MS = clamp(
  Number(config.connect_timeout_ms) || (Number(config.connect_timeout_seconds) || 8) * 1000,
  1000,
  30000,
);
const START_TIMEOUT_MS = Math.min((Number(config.start_timeout_seconds) || 300) * 1000, TOOL_TIMEOUT_MS);
const ACTIVE_PORT_WAIT_MS = Number(config.active_port_wait_ms) || 15000;
const POST_CHECK_RESERVE_MS = Math.min(8000, Math.max(1000, Math.round(TOOL_TIMEOUT_MS * 0.1)));
const LONG_CMD_THRESHOLD = Number(config.long_command_threshold) || 800;
const LONG_CMD_CHUNK = 350;
const OPENSTACK_TIMEOUT_MS = 30000;

const MCP_URL = new URL(config.mcp_url);
const MCP_HOST = MCP_URL.hostname;
const MCP_PORT = Number(MCP_URL.port || (MCP_URL.protocol === 'https:' ? 443 : 80));

// ------------------------------------------------------------------ OpenStack
let token = null;
let tokenExpires = 0;
let catalog = null;

async function openstackAuth() {
  const body = {
    auth: {
      identity: {
        methods: ['password'],
        password: {
          user: {
            name: secrets.os_username,
            domain: { name: 'Default' },
            password: secrets.os_password,
          },
        },
      },
      scope: { project: { id: secrets.os_project_id } },
    },
  };
  const res = await fetch(secrets.os_auth_url.replace(/\/$/, '') + '/auth/tokens', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal: AbortSignal.timeout(OPENSTACK_TIMEOUT_MS),
  });
  if (!res.ok) {
    throw new Error(`keystone auth failed: HTTP ${res.status} ${(await res.text()).slice(0, 300)}`);
  }
  token = res.headers.get('x-subject-token');
  const data = await res.json();
  tokenExpires = Date.parse(data.token.expires_at);
  catalog = data.token.catalog;
  log('openstack token ok, expires', data.token.expires_at);
}

async function getToken(force = false) {
  if (!force && token && Date.now() < tokenExpires - 60000) return token;
  await openstackAuth();
  return token;
}

function endpoint(serviceType) {
  const svc = catalog.find((s) => s.type === serviceType);
  if (!svc) throw new Error('no service ' + serviceType);
  const eps = svc.endpoints.filter((e) => e.interface === 'public');
  const ep = eps.find((e) => (e.region || e.region_id) === (config.os_region || 'ru-central')) || eps[0];
  if (!ep) throw new Error('no endpoint for ' + serviceType);
  return ep.url.replace(/\/$/, '');
}

async function osCall(method, serviceType, urlPath, body, timeoutMs = OPENSTACK_TIMEOUT_MS) {
  for (let attempt = 0; attempt < 2; attempt++) {
    const tok = await getToken(attempt > 0);
    const res = await fetch(endpoint(serviceType) + urlPath, {
      method,
      headers: { 'X-Auth-Token': tok, 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(clamp(timeoutMs, 1000, 60000)),
    });
    if (res.status === 401 && attempt === 0) continue;
    const text = await res.text();
    if (!res.ok) throw new Error(`${method} ${serviceType}${urlPath}: HTTP ${res.status} ${text.slice(0, 300)}`);
    return text ? JSON.parse(text) : null;
  }
  throw new Error('osCall failed');
}

async function getServer(timeoutMs = OPENSTACK_TIMEOUT_MS) {
  const r = await osCall('GET', 'compute', `/servers/${config.server_id}`, undefined, timeoutMs);
  return r.server;
}

async function serverAction(action, timeoutMs = OPENSTACK_TIMEOUT_MS) {
  await osCall('POST', 'compute', `/servers/${config.server_id}/action`, { [action]: null }, timeoutMs);
}

function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms));
}

// ------------------------------------------------------------------ Windows-MCP upstream
function upstreamHeaders() {
  return {
    Authorization: `Bearer ${secrets.mcp_auth_key}`,
    // Close the TCP connection after every HTTP response: between calls the bridge must not
    // keep a connection to port 8000 open (the VM idle watchdog counts it as activity).
    Connection: 'close',
  };
}

function tcpPortOpen(host, port, timeoutMs = 2000) {
  return new Promise((resolve) => {
    let done = false;
    const socket = net.connect({ host, port });
    const finish = (ok) => {
      if (done) return;
      done = true;
      clearTimeout(timer);
      socket.removeAllListeners();
      socket.destroy();
      resolve(ok);
    };
    const timer = setTimeout(() => finish(false), timeoutMs);
    socket.once('connect', () => finish(true));
    socket.once('error', () => finish(false));
    socket.once('timeout', () => finish(false));
  });
}

// One short MCP session: connect with a bounded timeout, run fn, always close.
// No session or HTTP keep-alive connection survives the call.
async function withUpstream(fn, opts = {}) {
  const connectTimeoutMs = opts.connectTimeoutMs || CONNECT_TIMEOUT_MS;
  const timeoutMs = opts.timeoutMs || TOOL_TIMEOUT_MS;
  const transport = new StreamableHTTPClientTransport(MCP_URL, {
    requestInit: { headers: upstreamHeaders() },
  });
  const client = new Client({ name: 'manage-windows-bridge', version: '0.2.0' });
  let connectTimer = null;
  let fnTimer = null;
  let cancelReject = null;
  const cancelPromise = new Promise((_, reject) => {
    cancelReject = reject;
  });
  const cancel = (reason) => {
    try {
      void transport.close();
    } catch {
      /* ignore */
    }
    cancelReject(reason instanceof Error ? reason : new Error(String(reason)));
  };
  try {
    opts.registerCancel?.(cancel);
    await Promise.race([
      client.connect(transport, { timeout: connectTimeoutMs }),
      new Promise((_, reject) => {
        connectTimer = setTimeout(() => {
          try {
            void transport.close();
          } catch {
            /* ignore */
          }
          reject(new Error(`MCP connect timeout after ${connectTimeoutMs} ms (${MCP_HOST}:${MCP_PORT})`));
        }, connectTimeoutMs);
      }),
      cancelPromise,
    ]);
    if (connectTimer) {
      clearTimeout(connectTimer);
      connectTimer = null;
    }
    return await Promise.race([
      fn(client),
      new Promise((_, reject) => {
        fnTimer = setTimeout(() => {
          reject(new Error(`MCP call timeout after ${timeoutMs} ms (${MCP_HOST}:${MCP_PORT})`));
        }, timeoutMs);
      }),
      cancelPromise,
    ]);
  } finally {
    if (connectTimer) clearTimeout(connectTimer);
    if (fnTimer) clearTimeout(fnTimer);
    try {
      await client.close();
    } catch {
      /* ignore */
    }
  }
}

async function callToolWithDeadline(client, name, args, deadline) {
  const remaining = deadline - Date.now();
  if (remaining <= 300) {
    throw new Error(`tool timeout budget exhausted before calling ${name} (tool_timeout_ms=${TOOL_TIMEOUT_MS})`);
  }
  try {
    return await client.callTool({ name, arguments: args }, undefined, { timeout: Math.floor(remaining) });
  } catch (e) {
    const msg = String(e?.message || e);
    if (/timeout|timed out/i.test(msg)) {
      throw new Error(`${name} timed out (tool_timeout_ms=${TOOL_TIMEOUT_MS}, remaining=${Math.round(remaining / 1000)}s): ${msg}`);
    }
    throw e;
  }
}

function chunkText(text, size) {
  const chars = Array.from(text);
  const chunks = [];
  for (let i = 0; i < chars.length; i += size) chunks.push(chars.slice(i, i + size).join(''));
  return chunks;
}

// Windows-MCP fails to accept/execute very long PowerShell `command` arguments (~1000+ chars).
// For long commands, write the script into a temp file on the VM in small chunks with the
// FileSystem tool (same MCP session), run the short wrapper with PowerShell, and always delete
// the temp file afterwards.
async function runLongPowerShell(client, args, deadline) {
  const id = `${Date.now()}-${crypto.randomBytes(6).toString('hex')}`;
  const psPath = `C:\\ProgramData\\manage-windows\\bridge-tmp-${id}.ps1`;
  const script = '\uFEFF' + args.command;
  const chunks = chunkText(script, LONG_CMD_CHUNK);
  const mainDeadline = deadline - 6000;
  let written = false;
  log(`long PowerShell command (${args.command.length} chars) -> temp file ${psPath} (${chunks.length} chunks)`);
  try {
    for (let i = 0; i < chunks.length; i++) {
      const wr = await callToolWithDeadline(
        client,
        'FileSystem',
        {
          mode: 'write',
          path: psPath,
          content: chunks[i],
          overwrite: i === 0,
          append: i > 0,
          encoding: 'utf-8',
        },
        mainDeadline,
      );
      if (wr?.isError) {
        const txt = (wr.content || []).map((c) => (c.type === 'text' ? c.text : c.type)).join(' ');
        throw new Error(`temp file write failed (chunk ${i + 1}/${chunks.length}): ${txt.slice(0, 300)}`);
      }
      written = true;
    }
    const safePath = psPath.replace(/'/g, "''");
    // ExecutionPolicy may block .ps1 files; run the content as a script block instead.
    const wrapper =
      `& ([ScriptBlock]::Create((Get-Content -LiteralPath '${safePath}' -Raw))); ` +
      `Remove-Item -LiteralPath '${safePath}' -Force -ErrorAction SilentlyContinue`;
    const callArgs = { ...args, command: wrapper };
    return await callToolWithDeadline(client, 'PowerShell', callArgs, mainDeadline);
  } finally {
    if (written) {
      const cleanupDeadline = Math.min(deadline, Date.now() + 8000);
      try {
        await callToolWithDeadline(client, 'FileSystem', { mode: 'delete', path: psPath }, cleanupDeadline);
        log(`removed temp file ${psPath}`);
      } catch (e) {
        log(`temp file cleanup failed for ${psPath}: ${e?.message || e}`);
      }
    }
  }
}

async function runUpstreamTool(client, name, args, deadline) {
  if (name === 'PowerShell' && typeof args?.command === 'string' && args.command.length > LONG_CMD_THRESHOLD) {
    return await runLongPowerShell(client, args, deadline);
  }
  return await callToolWithDeadline(client, name, args, deadline);
}

function readCachedTools() {
  try {
    return JSON.parse(fs.readFileSync(TOOLS_CACHE, 'utf8'));
  } catch {
    return fallbackTools;
  }
}

function writeCachedTools(tools) {
  try {
    fs.writeFileSync(TOOLS_CACHE, JSON.stringify(tools, null, 1));
  } catch {
    /* ignore */
  }
}

// Minimal list so the tools are visible even before the first successful connection.
const fallbackTools = [
  ['Screenshot', 'Take a screenshot of the Windows desktop (powers the VM on if needed).'],
  ['Snapshot', 'Capture the desktop state: windows, UI element tree, optional screenshot.'],
  ['Click', 'Click at screen coordinates.'],
  ['Type', 'Type text.'],
  ['Shortcut', 'Press a keyboard shortcut.'],
  ['App', 'Launch, switch, resize and move application windows.'],
  ['PowerShell', 'Run a PowerShell command in Windows.'],
  ['FileSystem', 'Read, write, copy, move, delete, list and search files in Windows.'],
  ['Process', 'List running processes or kill one by pid/name.'],
  ['Clipboard', 'Get or set the Windows clipboard.'],
  ['Wait', 'Pause for N seconds.'],
].map(([name, description]) => ({ name, description, inputSchema: { type: 'object', properties: {}, additionalProperties: true } }));

const BRIDGE_TOOLS = [
  {
    name: 'vm_status',
    description:
      'State of the Windows test VM: OpenStack status (ACTIVE/SHUTOFF), IP, Windows-MCP reachability, idle shutdown setting. Read-only, does not power the VM on.',
    inputSchema: { type: 'object', properties: {}, additionalProperties: false },
  },
  {
    name: 'vm_start',
    description:
      'Power the Windows test VM on (if it is off) and wait until Windows-MCP answers. Normally not needed: every Windows-MCP tool does this automatically.',
    inputSchema: { type: 'object', properties: {}, additionalProperties: false },
  },
  {
    name: 'vm_stop',
    description:
      'Power the Windows test VM off now (graceful shutdown inside Windows when reachable, otherwise OpenStack stop). The VM also shuts down by itself after idle_minutes of inactivity.',
    inputSchema: { type: 'object', properties: {}, additionalProperties: false },
  },
  {
    name: 'vm_keepalive',
    description:
      'Touch the keepalive file inside Windows so the idle-shutdown watchdog does not power the VM off for the next idle_minutes. Long MCP tool calls already count as activity.',
    inputSchema: { type: 'object', properties: {}, additionalProperties: false },
  },
];

// ------------------------------------------------------------------ power management
async function waitMcpPort(deadline, pollMs = 2000) {
  while (Date.now() < deadline) {
    const remaining = deadline - Date.now();
    if (remaining <= 0) break;
    const ok = await tcpPortOpen(MCP_HOST, MCP_PORT, Math.min(2000, Math.max(300, remaining)));
    if (ok) return true;
    const left = deadline - Date.now();
    if (left <= 0) break;
    await sleep(Math.min(pollMs, left));
  }
  return false;
}

async function ensureReady(deadline = Date.now() + START_TIMEOUT_MS) {
  const callTimeout = () => Math.min(10000, Math.max(1000, deadline - Date.now()));
  let srv = await getServer(callTimeout());
  let status = srv.status;
  let justStarted = false;
  if (status === 'SHUTOFF' || status === 'STOPPED') {
    log('server is', status, '— starting');
    await serverAction('os-start', callTimeout());
    justStarted = true;
    while (Date.now() < deadline) {
      await sleep(Math.min(3000, Math.max(0, deadline - Date.now())));
      if (Date.now() >= deadline) break;
      srv = await getServer(callTimeout());
      status = srv.status;
      if (status === 'ACTIVE') break;
      if (status === 'ERROR') throw new Error('OpenStack server went to ERROR after start');
    }
    if (status !== 'ACTIVE') throw new Error(`server did not become ACTIVE in time (status=${status})`);
  } else if (status !== 'ACTIVE') {
    // e.g. REBOOT, BUILD, HARD_REBOOT — wait a bit
    justStarted = true;
    while (Date.now() < deadline && srv.status !== 'ACTIVE') {
      await sleep(Math.min(3000, Math.max(0, deadline - Date.now())));
      if (Date.now() >= deadline) break;
      srv = await getServer(callTimeout());
    }
    status = srv.status;
    if (status !== 'ACTIVE') throw new Error(`server did not become ACTIVE in time (status=${status})`);
  }

  // Readiness check is TCP-only: it must not open a second MCP session.
  const portDeadline = justStarted ? deadline : Math.min(deadline, Date.now() + ACTIVE_PORT_WAIT_MS);
  const ok = await waitMcpPort(portDeadline);
  if (!ok) {
    let st = status;
    try {
      st = (await getServer(Math.min(5000, Math.max(1000, deadline - Date.now())))).status;
    } catch {
      /* keep last known status */
    }
    throw new Error(
      `Windows-MCP port ${MCP_PORT} on ${MCP_HOST} is not reachable (VM state=${st}); bridge cannot open MCP session`,
    );
  }
  return srv;
}

function textResult(text, isError = false) {
  return { content: [{ type: 'text', text }], ...(isError ? { isError: true } : {}) };
}

async function vmStatus() {
  try {
    const srv = await getServer();
    let ip = config.ip || null;
    let ready = false;
    if (srv.status === 'ACTIVE') {
      ready = await tcpPortOpen(MCP_HOST, MCP_PORT, Math.min(3000, CONNECT_TIMEOUT_MS));
    }
    return {
      name: config.name,
      server_id: config.server_id,
      status: srv.status,
      ip,
      mcp_ready: ready,
      idle_shutdown_minutes: config.idle_minutes,
    };
  } catch (e) {
    return { name: config.name, error: String(e.message || e) };
  }
}

const KEEPALIVE_COMMAND =
  "New-Item -ItemType Directory -Force -Path 'C:\\ProgramData\\manage-windows' | Out-Null; Set-Content -Path 'C:\\ProgramData\\manage-windows\\keepalive' -Value (Get-Date -Format o)";

async function handleBridgeTool(name, args) {
  if (name === 'vm_status') {
    return textResult(JSON.stringify(await vmStatus(), null, 1));
  }
  if (name === 'vm_start') {
    try {
      const deadline = Date.now() + START_TIMEOUT_MS;
      const srv = await ensureReady(deadline);
      return textResult(JSON.stringify({ status: srv.status, ip: config.ip, mcp_ready: true, name: config.name }, null, 1));
    } catch (e) {
      return textResult(`vm_start failed: ${e.message || e}`, true);
    }
  }
  if (name === 'vm_stop') {
    try {
      const srv = await getServer(10000);
      if (srv.status === 'SHUTOFF') return textResult(JSON.stringify({ status: 'SHUTOFF', already_off: true }));
      // graceful shutdown from inside Windows when MCP is reachable
      let graceful = false;
      try {
        if (await tcpPortOpen(MCP_HOST, MCP_PORT, Math.min(3000, CONNECT_TIMEOUT_MS))) {
          await withUpstream(
            async (client) => {
              await callToolWithDeadline(
                client,
                'PowerShell',
                { command: 'shutdown.exe /s /t 3 /f' },
                Date.now() + 15000,
              );
            },
            { timeoutMs: 20000 },
          );
          graceful = true;
        }
      } catch (e) {
        log('graceful stop failed:', e.message);
      }
      const deadline = Date.now() + (graceful ? 90000 : 0);
      let st = srv.status;
      while (graceful && Date.now() < deadline) {
        await sleep(3000);
        st = (await getServer(10000)).status;
        if (st === 'SHUTOFF') break;
      }
      if (st !== 'SHUTOFF') {
        await serverAction('os-stop', 15000);
        const d2 = Date.now() + 60000;
        while (Date.now() < d2) {
          await sleep(2000);
          st = (await getServer(10000)).status;
          if (st === 'SHUTOFF') break;
        }
      }
      return textResult(JSON.stringify({ status: st, graceful }));
    } catch (e) {
      return textResult(`vm_stop failed: ${e.message || e}`, true);
    }
  }
  if (name === 'vm_keepalive') {
    const t0 = Date.now();
    const deadline = t0 + TOOL_TIMEOUT_MS - POST_CHECK_RESERVE_MS;
    let vmBefore = 'unknown';
    let vmAfter = 'unknown';
    try {
      const srv = await ensureReady(deadline);
      vmBefore = srv.status;
      log(`vm_keepalive pre vm_before=${vmBefore} cmd_len=${KEEPALIVE_COMMAND.length}`);
      let res;
      try {
        res = await withUpstream(
          async (client) => await callToolWithDeadline(client, 'PowerShell', { command: KEEPALIVE_COMMAND }, deadline),
          { timeoutMs: Math.max(1000, deadline - Date.now()) },
        );
      } catch (e) {
        try {
          vmAfter = (await getServer(8000)).status;
        } catch {
          /* ignore */
        }
        if (vmBefore === 'ACTIVE' && vmAfter !== 'unknown' && vmAfter !== 'ACTIVE') {
          return textResult(
            `vm_keepalive failed: VM ${config.name} shut down during the call (state ${vmBefore} -> ${vmAfter}): ${e.message || e}`,
            true,
          );
        }
        throw e;
      }
      try {
        vmAfter = (await getServer(8000)).status;
      } catch {
        /* ignore */
      }
      log(`vm_keepalive post vm_after=${vmAfter}`);
      if (vmAfter !== 'ACTIVE' && vmAfter !== 'unknown') {
        return textResult(
          `vm_keepalive failed: VM ${config.name} is ${vmAfter} after the call (was ${vmBefore}); it shut down during the call`,
          true,
        );
      }
      return textResult(
        `keepalive touched; VM stays on until ${config.idle_minutes || 30} min after the last activity. ${JSON.stringify(res?.content?.map((c) => (c.type === 'text' ? c.text : c.type)) || [])}`,
      );
    } catch (e) {
      return textResult(`vm_keepalive failed: ${e.message || e}`, true);
    } finally {
      log(
        `call end tool=vm_keepalive cmd_len=${KEEPALIVE_COMMAND.length} vm_before=${vmBefore} vm_after=${vmAfter} duration_ms=${Date.now() - t0} ok=${vmAfter === 'ACTIVE'}`,
      );
    }
  }
  return null;
}

// ------------------------------------------------------------------ MCP server
const server = new Server(
  { name: 'manage-windows', version: '0.2.0' },
  {
    capabilities: { tools: {} },
    instructions:
      `Windows test VM "${config.name}" (${config.ip}). Tools are callable directly: windows_vm_status, windows_vm_start, windows_vm_stop, windows_vm_keepalive plus Windows-MCP tools (Screenshot, Snapshot, Click, Type, PowerShell, FileSystem, App, ...). Any Windows-MCP tool powers the VM on automatically (about a minute) when it is off; the VM shuts itself down after ${config.idle_minutes || 30} minutes without activity.`,
  },
);

server.setRequestHandler(ListToolsRequestSchema, async () => {
  // Tools come from the local cache: listing tools must not open an MCP session.
  return { tools: [...BRIDGE_TOOLS, ...readCachedTools()] };
});

server.setRequestHandler(CallToolRequestSchema, async (req) => {
  const name = req.params.name;
  const args = req.params.arguments || {};
  const cmdLen = typeof args.command === 'string' ? args.command.length : 0;
  const t0 = Date.now();
  let vmBefore = 'unknown';
  let vmAfter = 'unknown';
  let ok = false;
  log(`call start tool=${name} cmd_len=${cmdLen}`);
  try {
    const bridgeResult = await handleBridgeTool(name, args);
    if (bridgeResult) {
      try {
        const parsed = JSON.parse(bridgeResult.content?.[0]?.text || '');
        if (parsed && typeof parsed.status === 'string') {
          vmBefore = parsed.status;
          vmAfter = parsed.status;
        }
      } catch {
        /* not JSON — fine */
      }
      ok = !bridgeResult.isError;
      return bridgeResult;
    }

    // proxied Windows-MCP tool
    const callDeadline = t0 + TOOL_TIMEOUT_MS;
    const workDeadline = callDeadline - POST_CHECK_RESERVE_MS;
    const srv = await ensureReady(workDeadline);
    vmBefore = srv.status;
    log(`call pre tool=${name} vm_before=${vmBefore}`);
    let result;
    let stopWatcher = false;
    let cancelUpstream = null;
    const stateWatcher = (async () => {
      while (!stopWatcher && Date.now() < workDeadline - 1000) {
        await sleep(Math.min(3000, Math.max(500, workDeadline - Date.now())));
        if (stopWatcher) break;
        try {
          const st = (await getServer(Math.min(5000, Math.max(1000, workDeadline - Date.now())))).status;
          if (st !== 'ACTIVE') {
            cancelUpstream?.(new Error(`VM ${config.name} entered state ${st} during the call`));
            break;
          }
        } catch {
          /* transient OpenStack error — keep waiting */
        }
      }
    })();
    try {
      result = await withUpstream(async (client) => await runUpstreamTool(client, name, args, workDeadline), {
        timeoutMs: Math.max(1000, workDeadline - Date.now()),
        registerCancel: (fn) => {
          cancelUpstream = fn;
        },
      });
      stopWatcher = true;
    } catch (e) {
      stopWatcher = true;
      try {
        vmAfter = (await getServer(Math.min(8000, Math.max(1000, callDeadline - Date.now())))).status;
        if (
          vmBefore === 'ACTIVE' &&
          vmAfter === 'ACTIVE' &&
          /fetch failed|econn|socket|network|connection|terminated|aborted|closed/i.test(String(e?.message || e))
        ) {
          // The connection may have dropped a moment before OpenStack reports SHUTOFF.
          const pollUntil = Math.min(callDeadline - 500, Date.now() + 8000);
          while (vmAfter === 'ACTIVE' && Date.now() < pollUntil) {
            await sleep(1000);
            try {
              vmAfter = (await getServer(Math.min(6000, Math.max(1000, pollUntil + 2000 - Date.now())))).status;
            } catch {
              /* keep previous */
            }
          }
        }
      } catch {
        /* ignore */
      }
      if (vmBefore === 'ACTIVE' && vmAfter !== 'unknown' && vmAfter !== 'ACTIVE') {
        return textResult(
          `windows tool "${name}" failed: VM ${config.name} shut down during the call (state ${vmBefore} -> ${vmAfter}): ${e?.message || e}`,
          true,
        );
      }
      throw e;
    }
    try {
      vmAfter = (await getServer(Math.min(8000, Math.max(1000, callDeadline - Date.now())))).status;
    } catch (e) {
      log('post-call state check failed:', e?.message || e);
      vmAfter = 'check_failed';
    }
    log(`call post tool=${name} vm_after=${vmAfter}`);
    if (vmAfter !== 'ACTIVE' && vmAfter !== 'check_failed') {
      return textResult(
        `windows tool "${name}" failed: VM ${config.name} is ${vmAfter} after the call (was ${vmBefore}); it shut down during the call`,
        true,
      );
    }
    ok = !result?.isError;
    return result;
  } catch (e) {
    ok = false;
    log('tool', name, 'failed:', e?.message || e);
    return textResult(`windows tool "${name}" failed: ${e?.message || e}`, true);
  } finally {
    // vm_keepalive logs its own complete end line with duration and state.
    if (name !== 'vm_keepalive') {
      log(
        `call end tool=${name} cmd_len=${cmdLen} vm_before=${vmBefore} vm_after=${vmAfter} duration_ms=${Date.now() - t0} ok=${ok}`,
      );
    }
  }
});

const transport = new StdioServerTransport();
await server.connect(transport);
log(
  'bridge started; vm=',
  config.name,
  config.ip,
  'server_id=',
  config.server_id,
  'tool_timeout_ms=',
  TOOL_TIMEOUT_MS,
  'connect_timeout_ms=',
  CONNECT_TIMEOUT_MS,
);
