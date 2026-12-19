import { sleep, withTimeout } from './limits.mjs';
import { tcpOpen } from './ssh.mjs';

const KNOWN_STATUSES = new Set([
  'ACTIVE', 'SHUTOFF', 'STOPPED', 'ERROR', 'REBOOT', 'HARD_REBOOT',
  'BUILD', 'REBUILD', 'MIGRATING', 'RESIZE', 'VERIFY_RESIZE',
]);

const INTERMEDIATE = new Set(['REBOOT', 'HARD_REBOOT', 'BUILD', 'REBUILD', 'MIGRATING', 'RESIZE', 'VERIFY_RESIZE']);

function log(...a) {
  process.stderr.write(`[manage-linux ${new Date().toISOString()}] ${a.join(' ')}\n`);
}

export function createGuard({ config, openstack, ssh }) {
  const startTimeoutSec = Number(config.start_timeout_seconds || 300);
  let sharedReady = null;

  async function getServer(timeoutMs = 20000) {
    return openstack.getServer(timeoutMs);
  }

  async function waitStatus(target, timeoutMs) {
    const deadline = Date.now() + timeoutMs;
    let last = null;
    while (Date.now() < deadline) {
      const remaining = Math.max(1000, deadline - Date.now());
      const srv = await openstack.getServer(Math.min(20000, remaining));
      last = srv;
      if (srv.status === target) return srv;
      if (srv.status === 'ERROR') {
        const fault = srv.fault ? `: ${srv.fault.message || JSON.stringify(srv.fault)}` : '';
        throw new Error(`сервер ${config.name} в состоянии ERROR${fault}`);
      }
      if (last && !KNOWN_STATUSES.has(srv.status)) {
        throw new Error(`сервер ${config.name} в неизвестном состоянии ${srv.status}`);
      }
      await sleep(Math.min(3000, Math.max(0, deadline - Date.now())));
    }
    throw new Error(`ожидание ACTIVE: таймаут ${Math.round(timeoutMs / 1000)}s (последний статус=${last?.status || 'unknown'})`);
  }

  async function checkSshReady(timeoutMs = 5000) {
    const tcpMs = Math.min(timeoutMs, 3000);
    const okTcp = await tcpOpen(ssh.host, ssh.port, tcpMs);
    if (!okTcp) return false;
    const rest = Math.max(1000, timeoutMs - tcpMs);
    return await ssh.check(rest);
  }

  async function checkXReady(timeoutMs = 10000) {
    try {
      const r = await ssh.run('manage-linux-x xdpyinfo >/dev/null 2>&1', { timeoutMs, useWrapper: false });
      return r.code === 0 && !r.timedOut;
    } catch {
      return false;
    }
  }

  async function readIdleMinutes() {
    try {
      const r = await ssh.run("cat /etc/manage-linux/idle-shutdown.json 2>/dev/null || true", { timeoutMs: 8000, useWrapper: false });
      if (r.code === 0 && r.stdout.trim()) {
        const data = JSON.parse(r.stdout);
        if (typeof data.idle_minutes === 'number') return data.idle_minutes;
      }
    } catch { /* fall back */ }
    return config.idle_minutes ?? null;
  }

  async function getUptimeSeconds() {
    try {
      const r = await ssh.run('cut -d. -f1 /proc/uptime', { timeoutMs: 8000, useWrapper: false });
      if (r.code === 0) {
        const n = Number(r.stdout.trim());
        if (Number.isFinite(n)) return n;
      }
    } catch { /* ignore */ }
    return null;
  }

  async function doEnsureReady(deadline) {
    const t0 = Date.now();
    const callDeadlineEnd = deadline && typeof deadline.end === 'number'
      ? deadline.end
      : t0 + Number(config.call_deadline_ms || 540000);
    const budgetLeft = (reserveMs = 5000) => Math.max(0, callDeadlineEnd - Date.now() - reserveMs);
    const boundedWait = async (target, maxMs, label) => {
      const ms = Math.min(maxMs, budgetLeft(3000));
      if (ms <= 0) throw new Error(`общий дедлайн вызова исчерпан перед ${label}`);
      return waitStatus(target, Math.max(1000, ms));
    };

    let srv = await openstack.getServer(Math.min(20000, Math.max(1000, budgetLeft(1000))));
    let started = false;
    let restarts = 0;
    if (!KNOWN_STATUSES.has(srv.status)) {
      throw new Error(`сервер ${config.name} в неизвестном состоянии ${srv.status}`);
    }
    if (srv.status === 'ERROR') {
      const fault = srv.fault ? `: ${srv.fault.message || JSON.stringify(srv.fault)}` : '';
      throw new Error(`сервер ${config.name} в состоянии ERROR${fault}`);
    }
    if (srv.status === 'SHUTOFF' || srv.status === 'STOPPED') {
      log(`waking ${config.name} (${srv.status})`);
      await openstack.serverAction('os-start');
      started = true;
      srv = await boundedWait('ACTIVE', 120000, 'ожидания ACTIVE');
    } else if (INTERMEDIATE.has(srv.status)) {
      srv = await boundedWait('ACTIVE', 60000, 'ожидания ACTIVE');
    } else if (srv.status !== 'ACTIVE') {
      throw new Error(`сервер ${config.name} в неожиданном состоянии ${srv.status}`);
    }

    // Recheck the Nova status when SSH/X readiness probes fail. If the machine went
    // SHUTOFF/STOPPED while we were waiting, restart it once per call (within the deadline).
    async function recheckAndRestartIfDown(context) {
      let st;
      try {
        st = await openstack.getServer(Math.min(10000, Math.max(1000, budgetLeft(1000))));
      } catch (e) {
        log(`status recheck during ${context} failed: ${e.message || e}`);
        return false;
      }
      if (!KNOWN_STATUSES.has(st.status)) {
        throw new Error(`сервер ${config.name} в неизвестном состоянии ${st.status}`);
      }
      if (st.status === 'ERROR') {
        const fault = st.fault ? `: ${st.fault.message || JSON.stringify(st.fault)}` : '';
        throw new Error(`сервер ${config.name} в состоянии ERROR${fault}`);
      }
      if (st.status === 'SHUTOFF' || st.status === 'STOPPED') {
        if (restarts >= 1) {
          throw new Error(
            `машина выключилась во время ожидания ${context} (статус=${st.status}); повторный запуск уже выполнялся`,
          );
        }
        restarts += 1;
        log(`server ${config.name} is ${st.status} while waiting for ${context}; restarting (1/1)`);
        try {
          await openstack.serverAction('os-start');
          started = true;
          srv = await boundedWait('ACTIVE', 120000, `повторного запуска после ${context}`);
        } catch (e) {
          throw new Error(
            `машина выключилась во время ожидания ${context} (статус=${st.status}); повторный запуск не помог: ${e.message}`,
          );
        }
        return true;
      }
      return false;
    }

    // Wait for SSH readiness up to start_timeout_seconds.
    let sshDeadline = Date.now() + startTimeoutSec * 1000;
    let sshOk = false;
    let lastErr = null;
    while (Date.now() < sshDeadline && budgetLeft(1000) > 0) {
      const remaining = Math.min(10000, sshDeadline - Date.now(), budgetLeft(1000));
      if (remaining <= 0) break;
      try {
        if (await checkSshReady(Math.max(1000, remaining))) {
          sshOk = true;
          break;
        }
      } catch (e) {
        lastErr = e;
      }
      if (await recheckAndRestartIfDown('SSH')) {
        sshDeadline = Math.min(callDeadlineEnd - 3000, Date.now() + startTimeoutSec * 1000);
        continue;
      }
      const pause = Math.min(5000, Math.max(0, sshDeadline - Date.now()), budgetLeft(1000));
      if (pause > 0) await sleep(pause);
    }
    if (!sshOk) {
      let st = srv.status;
      try {
        st = (await openstack.getServer(Math.min(8000, Math.max(1000, budgetLeft(1000))))).status;
      } catch { /* ignore */ }
      if (restarts >= 1 && (st === 'SHUTOFF' || st === 'STOPPED')) {
        throw new Error(
          `машина выключилась во время ожидания SSH (статус=${st}); повторный запуск не помог`,
        );
      }
      const elapsed = Math.round((Date.now() - t0) / 1000);
      throw new Error(
        `ожидание SSH: не готово за ${startTimeoutSec}s (прошло ${elapsed}s, статус=${st}, ip=${config.ip})` +
        (lastErr ? `; последняя ошибка: ${lastErr.message}` : '') +
        '; проверьте консоль и linux_logs unit=system',
      );
    }

    // Wait for X session readiness up to 60s.
    let xDeadline = Date.now() + 60000;
    let xOk = false;
    while (Date.now() < xDeadline && budgetLeft(1000) > 0) {
      const remaining = Math.min(10000, xDeadline - Date.now(), budgetLeft(1000));
      if (remaining <= 0) break;
      if (await checkXReady(Math.max(1000, remaining))) {
        xOk = true;
        break;
      }
      if (await recheckAndRestartIfDown('X-сессии')) {
        xDeadline = Math.min(callDeadlineEnd - 3000, Date.now() + 60000);
        continue;
      }
      const pause = Math.min(5000, Math.max(0, xDeadline - Date.now()), budgetLeft(1000));
      if (pause > 0) await sleep(pause);
    }
    if (!xOk) {
      const elapsed = Math.round((Date.now() - t0) / 1000);
      throw new Error(
        `ожидание X-сессии: не готово за 60s (прошло ${elapsed}s, ip=${config.ip}); проверьте linux_logs unit=session`,
      );
    }

    const seconds = Math.round((Date.now() - t0) / 1000);
    return { server: srv, started, ssh_ready: true, x_ready: true, seconds };
  }

  function ensureReady(deadline) {
    if (!sharedReady) {
      sharedReady = doEnsureReady(deadline).finally(() => { sharedReady = null; });
    }
    return sharedReady;
  }

  async function vmStatus(timeoutMs = 28000) {
    const work = (async () => {
      const srv = await openstack.getServer(Math.min(20000, timeoutMs));
      let sshReady = false;
      let xReady = false;
      let idleMinutes = config.idle_minutes ?? null;
      let uptime = null;
      if (srv.status === 'ACTIVE') {
        sshReady = await checkSshReady(5000);
        if (sshReady) {
          xReady = await checkXReady(6000);
          idleMinutes = await readIdleMinutes();
          uptime = await getUptimeSeconds();
        }
      }
      const ips = [];
      for (const net of Object.values(srv.addresses || {})) {
        for (const a of net || []) if (a.addr && !a.addr.includes(':')) ips.push(a.addr);
      }
      return {
        name: config.name,
        server_id: config.server_id,
        status: srv.status,
        ip: ips[0] || config.ip,
        ssh_ready: sshReady,
        x_ready: xReady,
        idle_shutdown_minutes: idleMinutes,
        uptime_seconds: uptime,
      };
    })();
    return withTimeout(work, timeoutMs, 'vm_status');
  }

  return { ensureReady, vmStatus, checkSshReady, checkXReady, readIdleMinutes, getUptimeSeconds, waitStatus, getServer };
}

export default createGuard;
