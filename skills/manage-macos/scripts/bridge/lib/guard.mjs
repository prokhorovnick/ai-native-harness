import net from 'node:net';

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function log(...a) {
  process.stderr.write(`[manage-macos ${new Date().toISOString()}] ${a.join(' ')}\n`);
}

async function tcpOpen(host, port, timeoutMs = 3000) {
  return new Promise((resolve) => {
    const sock = net.connect({ host, port });
    let done = false;
    const finish = (ok) => {
      if (done) return;
      done = true;
      try { sock.destroy(); } catch { /* ignore */ }
      resolve(ok);
    };
    sock.setTimeout(timeoutMs);
    sock.once('connect', () => finish(true));
    sock.once('timeout', () => finish(false));
    sock.once('error', () => finish(false));
  });
}

export function createGuard({ config, secrets, openstack, ssh, vnc }) {
  const startTimeoutSec = Number(config.start_timeout_seconds || 300);
  const sshUser = config.ssh?.user || 'tester';

  async function waitStatus(target, timeoutMs) {
    const deadline = Date.now() + timeoutMs;
    let last = null;
    while (Date.now() < deadline) {
      const srv = await openstack.getServer();
      last = srv;
      if (srv.status === target) return srv;
      if (srv.status === 'ERROR') {
        const fault = srv.fault ? `: ${srv.fault.message || JSON.stringify(srv.fault)}` : '';
        const err = new Error(`server ${config.name} is in ERROR${fault}`);
        err.details = { status: srv.status, ip: config.ip, ssh_ready: false, vnc_ready: false, console_user: null };
        throw err;
      }
      await sleep(2000);
    }
    const err = new Error(`timeout waiting for server status ${target} after ${Math.round(timeoutMs / 1000)}s (last=${last?.status})`);
    err.details = { status: last?.status, ip: config.ip, ssh_ready: false, vnc_ready: false, console_user: null };
    throw err;
  }

  async function checkSshReady(timeoutMs = 8000) {
    const okTcp = await tcpOpen(ssh.host, ssh.port, Math.min(timeoutMs, 4000));
    if (!okTcp) return false;
    return await ssh.check(timeoutMs);
  }

  async function checkVncReady(timeoutMs = 3000) {
    return await tcpOpen(vnc.host, vnc.port, timeoutMs);
  }

  async function getConsoleUser() {
    try {
      const r = await ssh.run('who', { timeoutMs: 10000, useWrapper: false });
      if (r.code !== 0) return null;
      const re = new RegExp(`^${sshUser.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\s+console\\b`, 'm');
      return re.test(r.stdout) ? sshUser : null;
    } catch (e) {
      log('who check failed:', e?.message || e);
      return null;
    }
  }

  async function readIdleMinutes() {
    try {
      const r = await ssh.run(
        "cat '/Library/Application Support/manage-macos/idle-shutdown.json' 2>/dev/null || true",
        { timeoutMs: 10000, useWrapper: false },
      );
      if (r.code === 0 && r.stdout.trim()) {
        const data = JSON.parse(r.stdout);
        if (typeof data.idle_minutes === 'number') return data.idle_minutes;
      }
    } catch {
      /* fall back to config */
    }
    return config.idle_minutes ?? null;
  }

  async function ensureReady({ needScreen = false } = {}) {
    let srv = await openstack.getServer();
    let started = false;

    if (srv.status === 'ERROR') {
      const fault = srv.fault ? `: ${srv.fault.message || JSON.stringify(srv.fault)}` : '';
      const err = new Error(`server ${config.name} is in ERROR${fault}`);
      err.details = { status: srv.status, ip: config.ip, ssh_ready: false, vnc_ready: false, console_user: null, started };
      throw err;
    }

    if (srv.status === 'SHUTOFF' || srv.status === 'STOPPED') {
      await openstack.serverAction('os-start');
      started = true;
      srv = await waitStatus('ACTIVE', 120000);
    } else if (srv.status !== 'ACTIVE') {
      srv = await waitStatus('ACTIVE', 120000);
    }

    const deadline = Date.now() + startTimeoutSec * 1000;
    let sshOk = false;
    while (Date.now() < deadline) {
      if (await checkSshReady()) {
        sshOk = true;
        break;
      }
      await sleep(2000);
    }
    if (!sshOk) {
      let last = null;
      try { last = await openstack.getServer(); } catch { /* ignore */ }
      const err = new Error(
        `SSH is not ready after ${startTimeoutSec}s (status=${last?.status || srv.status}, ip=${config.ip})`,
      );
      err.details = {
        status: last?.status || srv.status,
        ip: config.ip,
        ssh_ready: false,
        vnc_ready: needScreen ? await checkVncReady().catch(() => false) : false,
        console_user: null,
        started,
      };
      throw err;
    }

    if (needScreen) await vnc.ensureConnected();

    let consoleUser = await getConsoleUser();
    if (!consoleUser) {
      try {
        await vnc.ensureConnected();
        await vnc.typeText(secrets.tester_password);
        await vnc.key('enter');
        const loginDeadline = Date.now() + 60000;
        while (Date.now() < loginDeadline) {
          await sleep(2000);
          consoleUser = await getConsoleUser();
          if (consoleUser) break;
        }
      } catch (e) {
        log('console login via VNC failed:', e?.message || e);
      }
    }

    const vncReady = vnc.isConnected() || (await checkVncReady());
    return { server: srv, started, ssh_ready: true, vnc_ready: vncReady, console_user: consoleUser };
  }

  return { ensureReady, getConsoleUser, readIdleMinutes, checkSshReady, checkVncReady, waitStatus };
}

export default createGuard;
