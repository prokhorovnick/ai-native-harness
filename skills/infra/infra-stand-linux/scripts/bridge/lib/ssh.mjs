import { spawn } from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';

function shQuote(value) {
  return "'" + String(value).replace(/'/g, "'\\''") + "'";
}

function looksLikeHostKeyError(text) {
  return /REMOTE HOST IDENTIFICATION HAS CHANGED|Host key verification failed|host key.*changed/i.test(text || '');
}

function hostKeyError(knownHosts, host) {
  return new Error(
    `SSH host key mismatch for ${host}: удалите старую запись из known_hosts (${knownHosts}) и повторите подключение`,
  );
}

export function tcpOpen(host, port, timeoutMs = 3000) {
  return new Promise((resolve) => {
    let sock;
    let done = false;
    const finish = (ok) => {
      if (done) return;
      done = true;
      clearTimeout(timer);
      try { sock?.destroy(); } catch { /* ignore */ }
      resolve(ok);
    };
    const timer = setTimeout(() => finish(false), Math.max(1, timeoutMs));
    try {
      sock = net.connect({ host, port });
    } catch {
      finish(false);
      return;
    }
    sock.once('connect', () => finish(true));
    sock.once('error', () => finish(false));
    sock.once('timeout', () => finish(false));
  });
}

export function createSsh({ config }) {
  const sc = config.ssh || {};
  const host = sc.host || config.ip;
  const port = Number(sc.port || 22);
  const user = sc.user || 'tester';
  const key = sc.key;
  const knownHosts = sc.known_hosts;
  const baseOpts = [
    '-i', key,
    '-p', String(port),
    '-o', 'BatchMode=yes',
    '-o', 'StrictHostKeyChecking=accept-new',
    '-o', `UserKnownHostsFile=${knownHosts}`,
    '-o', 'ConnectTimeout=10',
    '-o', 'ServerAliveInterval=15',
    '-o', 'ServerAliveCountMax=3',
  ];
  const scpBaseOpts = [
    '-i', key,
    '-P', String(port),
    '-o', 'BatchMode=yes',
    '-o', 'StrictHostKeyChecking=accept-new',
    '-o', `UserKnownHostsFile=${knownHosts}`,
    '-o', 'ConnectTimeout=10',
  ];

  function runProcess(cmd, args, { input = null, timeoutMs = 120000 } = {}) {
    return new Promise((resolve) => {
      const started = Date.now();
      let child;
      try {
        child = spawn(cmd, args, { stdio: ['pipe', 'pipe', 'pipe'] });
      } catch (e) {
        resolve({ code: null, stdout: '', stderr: String(e.message || e), durationMs: 0, timedOut: false, spawnError: e });
        return;
      }
      const outChunks = [];
      const errChunks = [];
      let timedOut = false;
      let settled = false;
      let killTimer = null;
      const timer = setTimeout(() => {
        timedOut = true;
        try { child.kill('SIGTERM'); } catch { /* ignore */ }
        killTimer = setTimeout(() => { try { child.kill('SIGKILL'); } catch { /* ignore */ } }, 5000);
      }, Math.max(1, timeoutMs));
      const done = (code, signal = null, spawnError = null) => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        if (killTimer) clearTimeout(killTimer);
        resolve({
          code,
          signal,
          stdout: Buffer.concat(outChunks).toString('utf8'),
          stderr: Buffer.concat(errChunks).toString('utf8'),
          durationMs: Date.now() - started,
          timedOut,
          spawnError,
        });
      };
      child.stdout.on('data', (d) => outChunks.push(d));
      child.stderr.on('data', (d) => errChunks.push(d));
      child.on('error', (e) => done(null, null, e));
      child.on('close', (code, signal) => done(code, signal));
      if (input !== null && input !== undefined) child.stdin.end(input);
      else child.stdin.end();
    });
  }

  // Runs a command body over SSH. The script is passed on stdin, saved into a temporary
  // remote file and executed with bash (optionally wrapped by manage-linux-run and/or sudo).
  async function run(script, { timeoutMs = 120000, cwd = null, useWrapper = true, asRoot = false, connectTimeoutMs = 10000 } = {}) {
    const effTimeout = Math.max(1000, timeoutMs);
    const secs = Math.max(1, Math.ceil(effTimeout / 1000));
    const runner = useWrapper ? '/usr/local/bin/manage-linux-run /bin/bash' : '/bin/bash';
    const execLine = `${asRoot ? 'sudo -n ' : ''}${runner} "$tmp"`;
    const cd = cwd ? `cd ${shQuote(cwd)} || { rc=$?; rm -f "$tmp"; exit $rc; }\n` : '';
    const remote = [
      'tmp=$(mktemp /tmp/manage-linux-cmd.XXXXXX) || exit 1',
      'cat > "$tmp"',
      cd + `timeout --signal=TERM --kill-after=5 ${secs}s ${execLine}`,
      'rc=$?',
      'rm -f "$tmp"',
      'exit $rc',
    ].join('\n');
    const sshArgs = [...baseOpts, '-o', `ConnectTimeout=${Math.max(1, Math.ceil(connectTimeoutMs / 1000))}`, `${user}@${host}`, remote];
    const r = await runProcess('ssh', sshArgs, { input: script, timeoutMs: effTimeout + 7000 });
    if (r.spawnError) throw new Error(`ssh spawn failed: ${r.spawnError.message || r.spawnError}`);
    if (looksLikeHostKeyError(r.stderr)) throw hostKeyError(knownHosts, host);
    if (r.code === 124) r.timedOut = true;
    return r;
  }

  async function check(timeoutMs = 8000) {
    const t = Math.max(1000, timeoutMs);
    const sshArgs = [...baseOpts, '-o', `ConnectTimeout=${Math.min(10, Math.max(1, Math.ceil(t / 1000)))}`, `${user}@${host}`, 'true'];
    const r = await runProcess('ssh', sshArgs, { timeoutMs: t + 2000 });
    return r.code === 0 && !r.timedOut;
  }

  async function scpUpload(localPath, remotePath, timeoutMs = 300000) {
    if (!fs.existsSync(localPath)) throw new Error(`local file not found: ${localPath}`);
    const r = await runProcess('scp', [...scpBaseOpts, localPath, `${user}@${host}:${remotePath}`], { timeoutMs });
    if (r.spawnError) throw new Error(`scp spawn failed: ${r.spawnError.message || r.spawnError}`);
    if (looksLikeHostKeyError(r.stderr)) throw hostKeyError(knownHosts, host);
    if (r.timedOut) throw new Error('scp upload timed out');
    if (r.code !== 0) throw new Error(`scp upload failed: ${(r.stderr || r.stdout).slice(0, 500)}`);
    return fs.statSync(localPath).size;
  }

  async function scpDownload(remotePath, localPath, timeoutMs = 300000) {
    const r = await runProcess('scp', [...scpBaseOpts, `${user}@${host}:${remotePath}`, localPath], { timeoutMs });
    if (r.spawnError) throw new Error(`scp spawn failed: ${r.spawnError.message || r.spawnError}`);
    if (looksLikeHostKeyError(r.stderr)) throw hostKeyError(knownHosts, host);
    if (r.timedOut) throw new Error('scp download timed out');
    if (r.code !== 0) throw new Error(`scp download failed: ${(r.stderr || r.stdout).slice(0, 500)}`);
    return fs.statSync(localPath).size;
  }

  return { host, port, user, baseOpts, run, check, scpUpload, scpDownload };
}

export default createSsh;
