#!/usr/bin/env node
// MCP bridge for the Windows test VM (e.g. broker-vm-windows in CloudCore/OpenStack).
//
// OpenCode starts this process over stdio. It exposes:
//   - vm_status / vm_start / vm_stop / vm_keepalive  — power and state of the VM via OpenStack
//   - every tool of Windows-MCP (CursorTouch/Windows-MCP) running inside the VM,
//     proxied over streamable HTTP; calling any of them powers the VM on first (wake on demand).
//
// The VM shuts itself down after `idle_minutes` of inactivity (Windows scheduled task IdleShutdown),
// so it is normally SHUTOFF and costs nothing until the next tool call.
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

const CONFIG_DIR = process.env.MANAGE_WINDOWS_CONFIG_DIR || path.join(os.homedir(), '.config', 'manage-windows');
const config = JSON.parse(fs.readFileSync(path.join(CONFIG_DIR, 'config.json'), 'utf8'));
const secrets = JSON.parse(fs.readFileSync(path.join(CONFIG_DIR, 'secrets.json'), 'utf8'));
const TOOLS_CACHE = path.join(CONFIG_DIR, 'tools-cache.json');
const START_TIMEOUT_MS = (config.start_timeout_seconds || 300) * 1000;
const TOOL_TIMEOUT_MS = config.tool_timeout_ms || 3600000;

function log(...a) {
  process.stderr.write(`[manage-windows ${new Date().toISOString()}] ${a.join(' ')}\n`);
}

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
    signal: AbortSignal.timeout(30000),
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

async function osCall(method, serviceType, urlPath, body) {
  for (let attempt = 0; attempt < 2; attempt++) {
    const tok = await getToken(attempt > 0);
    const res = await fetch(endpoint(serviceType) + urlPath, {
      method,
      headers: { 'X-Auth-Token': tok, 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(60000),
    });
    if (res.status === 401 && attempt === 0) continue;
    const text = await res.text();
    if (!res.ok) throw new Error(`${method} ${serviceType}${urlPath}: HTTP ${res.status} ${text.slice(0, 300)}`);
    return text ? JSON.parse(text) : null;
  }
  throw new Error('osCall failed');
}

async function getServer() {
  const r = await osCall('GET', 'compute', `/servers/${config.server_id}`);
  return r.server;
}

async function serverAction(action) {
  await osCall('POST', 'compute', `/servers/${config.server_id}/action`, { [action]: null });
}

function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms));
}

// ------------------------------------------------------------------ Windows-MCP upstream
function upstreamHeaders() {
  const h = { Authorization: `Bearer ${secrets.mcp_auth_key}` };
  return h;
}

async function withUpstream(fn, timeoutMs = 30000) {
  const transport = new StreamableHTTPClientTransport(new URL(config.mcp_url), {
    requestInit: { headers: upstreamHeaders() },
  });
  const client = new Client({ name: 'manage-windows-bridge', version: '0.1.0' });
  try {
    await client.connect(transport);
    return await fn(client);
  } finally {
    try {
      await client.close();
    } catch {
      /* ignore */
    }
  }
}

async function upstreamTools(timeoutMs = 8000) {
  return withUpstream(async (client) => {
    const res = await client.listTools(undefined, { timeout: timeoutMs });
    return res.tools || [];
  }, timeoutMs);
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
async function mcpReady(timeoutMs = 8000) {
  try {
    await withUpstream(async (client) => {
      await client.listTools(undefined, { timeout: timeoutMs });
    }, timeoutMs);
    return true;
  } catch {
    return false;
  }
}

async function waitMcpReady(timeoutMs) {
  const deadline = Date.now() + timeoutMs;
  let last = null;
  while (Date.now() < deadline) {
    try {
      const tools = await upstreamTools(6000);
      if (tools.length) {
        writeCachedTools(tools);
        return true;
      }
    } catch (e) {
      last = e;
    }
    await sleep(4000);
  }
  log('waitMcpReady timeout', last?.message || '');
  return false;
}

async function ensureReady() {
  let srv = await getServer();
  let status = srv.status;
  if (status === 'SHUTOFF' || status === 'STOPPED') {
    log('server is', status, '— starting');
    await serverAction('os-start');
    const deadline = Date.now() + 120000;
    while (Date.now() < deadline) {
      await sleep(3000);
      srv = await getServer();
      status = srv.status;
      if (status === 'ACTIVE') break;
      if (status === 'ERROR') throw new Error('OpenStack server went to ERROR after start');
    }
    if (status !== 'ACTIVE') throw new Error(`server did not become ACTIVE (status=${status})`);
  } else if (status !== 'ACTIVE') {
    // e.g. REBOOT, BUILD, HARD_REBOOT — wait a bit
    const deadline = Date.now() + 60000;
    while (Date.now() < deadline && srv.status !== 'ACTIVE') {
      await sleep(3000);
      srv = await getServer();
    }
  }
  const ok = await waitMcpReady(START_TIMEOUT_MS);
  if (!ok) throw new Error('Windows-MCP did not answer in time after power on (see VM console / C:\\OEM\\logs\\provision.log)');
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
    if (srv.status === 'ACTIVE') ready = await mcpReady(5000);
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

async function handleBridgeTool(name, args) {
  if (name === 'vm_status') {
    return textResult(JSON.stringify(await vmStatus(), null, 1));
  }
  if (name === 'vm_start') {
    try {
      const srv = await ensureReady();
      return textResult(JSON.stringify({ status: srv.status, ip: config.ip, mcp_ready: true, name: config.name }, null, 1));
    } catch (e) {
      return textResult(`vm_start failed: ${e.message || e}`, true);
    }
  }
  if (name === 'vm_stop') {
    try {
      const srv = await getServer();
      if (srv.status === 'SHUTOFF') return textResult(JSON.stringify({ status: 'SHUTOFF', already_off: true }));
      // graceful shutdown from inside Windows when MCP is reachable
      let graceful = false;
      try {
        if (await mcpReady(4000)) {
          await withUpstream(async (client) => {
            await client.callTool(
              { name: 'PowerShell', arguments: { command: 'shutdown.exe /s /t 3 /f' } },
              undefined,
              { timeout: 15000 },
            );
          }, 20000);
          graceful = true;
        }
      } catch (e) {
        log('graceful stop failed:', e.message);
      }
      const deadline = Date.now() + (graceful ? 120000 : 0);
      let st = srv.status;
      while (graceful && Date.now() < deadline) {
        await sleep(3000);
        st = (await getServer()).status;
        if (st === 'SHUTOFF') break;
      }
      if (st !== 'SHUTOFF') {
        await serverAction('os-stop');
        const d2 = Date.now() + 60000;
        while (Date.now() < d2) {
          await sleep(2000);
          st = (await getServer()).status;
          if (st === 'SHUTOFF') break;
        }
      }
      return textResult(JSON.stringify({ status: st, graceful }));
    } catch (e) {
      return textResult(`vm_stop failed: ${e.message || e}`, true);
    }
  }
  if (name === 'vm_keepalive') {
    try {
      await ensureReady();
      const res = await withUpstream(async (client) => {
        return await client.callTool(
          {
            name: 'PowerShell',
            arguments: {
              command:
                "New-Item -ItemType Directory -Force -Path 'C:\\ProgramData\\manage-windows' | Out-Null; Set-Content -Path 'C:\\ProgramData\\manage-windows\\keepalive' -Value (Get-Date -Format o)",
            },
          },
          undefined,
          { timeout: 60000 },
        );
      }, 70000);
      return textResult(
        `keepalive touched; VM stays on until ${config.idle_minutes || 30} min after the last activity. ${JSON.stringify(res?.content?.map((c) => (c.type === 'text' ? c.text : c.type)) || [])}`,
      );
    } catch (e) {
      return textResult(`vm_keepalive failed: ${e.message || e}`, true);
    }
  }
  return null;
}

// ------------------------------------------------------------------ MCP server
const server = new Server(
  { name: 'manage-windows', version: '0.1.0' },
  {
    capabilities: { tools: {} },
    instructions:
      `Windows test VM "${config.name}" (${config.ip}). Tools are callable directly: windows_vm_status, windows_vm_start, windows_vm_stop, windows_vm_keepalive plus Windows-MCP tools (Screenshot, Snapshot, Click, Type, PowerShell, FileSystem, App, ...). Any Windows-MCP tool powers the VM on automatically (about a minute) when it is off; the VM shuts itself down after ${config.idle_minutes || 30} minutes without activity.`,
  },
);

server.setRequestHandler(ListToolsRequestSchema, async () => {
  const bridge = BRIDGE_TOOLS;
  let upstream = null;
  try {
    const srv = await getServer();
    if (srv.status === 'ACTIVE') {
      try {
        upstream = await upstreamTools(6000);
        if (upstream.length) writeCachedTools(upstream);
      } catch {
        upstream = null;
      }
    }
  } catch {
    upstream = null;
  }
  if (!upstream) upstream = readCachedTools();
  return { tools: [...bridge, ...upstream] };
});

server.setRequestHandler(CallToolRequestSchema, async (req) => {
  const name = req.params.name;
  const args = req.params.arguments || {};
  try {
    const bridgeResult = await handleBridgeTool(name, args);
    if (bridgeResult) return bridgeResult;
    // proxied Windows-MCP tool
    await ensureReady();
    const result = await withUpstream(async (client) => {
      return await client.callTool({ name, arguments: args }, undefined, { timeout: TOOL_TIMEOUT_MS });
    }, TOOL_TIMEOUT_MS + 30000);
    return result;
  } catch (e) {
    log('tool', name, 'failed:', e?.message || e);
    return textResult(`windows tool "${name}" failed: ${e?.message || e}`, true);
  }
});

const transport = new StdioServerTransport();
await server.connect(transport);
log('bridge started; vm=', config.name, config.ip, 'server_id=', config.server_id);
