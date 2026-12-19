import { spawn } from 'node:child_process';
import fs from 'node:fs';

function log(...a) {
  process.stderr.write(`[manage-macos ${new Date().toISOString()}] ${a.join(' ')}\n`);
}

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
    '-o', 'KexAlgorithms=ecdh-sha2-nistp256',
    '-o', 'BatchMode=yes',
    '-o', 'StrictHostKeyChecking=accept-new',
    '-o', `UserKnownHostsFile=${knownHosts}`,
    '-o', 'ConnectTimeout=10',
    '-o', 'ServerAliveInterval=30',
  ];
  const scpBaseOpts = [
    '-i', key,
    '-P', String(port),
    '-o', 'KexAlgorithms=ecdh-sha2-nistp256',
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
      const timer = setTimeout(() => {
        timedOut = true;
        try { child.kill('SIGTERM'); } catch { /* ignore */ }
        setTimeout(() => { try { child.kill('SIGKILL'); } catch { /* ignore */ } }, 1500);
      }, Math.max(1, timeoutMs));
      const done = (code, spawnError = null) => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        resolve({
          code,
          stdout: Buffer.concat(outChunks).toString('utf8'),
          stderr: Buffer.concat(errChunks).toString('utf8'),
          durationMs: Date.now() - started,
          timedOut,
          spawnError,
        });
      };
      child.stdout.on('data', (d) => outChunks.push(d));
      child.stderr.on('data', (d) => errChunks.push(d));
      child.on('error', (e) => done(null, e));
      child.on('close', (code) => done(code));
      if (input !== null && input !== undefined) {
        child.stdin.end(input);
      } else {
        child.stdin.end();
      }
    });
  }

  async function run(script, { timeoutMs = 120000, cwd = null, useWrapper = true } = {}) {
    // Тело команды передаётся в stdin, сохраняется на машине во временный файл.
    const cd = cwd ? `cd ${shQuote(cwd)} || { rc=$?; rm -f "$tmp"; exit $rc; }\n` : '';
    const runner = useWrapper ? '/usr/local/bin/manage-macos-run /bin/zsh' : '/bin/zsh';
    const remote = [
      'tmp=$(mktemp /tmp/manage-macos-cmd.XXXXXX) || exit 1',
      'cat > "$tmp"',
      cd + `${runner} "$tmp"`,
      'rc=$?',
      'rm -f "$tmp"',
      'exit $rc',
    ].join('\n');
    const r = await runProcess('ssh', [...baseOpts, `${user}@${host}`, remote], { input: script, timeoutMs });
    if (r.spawnError) throw new Error(`ssh spawn failed: ${r.spawnError.message || r.spawnError}`);
    if (looksLikeHostKeyError(r.stderr)) throw hostKeyError(knownHosts, host);
    return r;
  }

  async function check(timeoutMs = 8000) {
    const r = await runProcess('ssh', [...baseOpts, `${user}@${host}`, 'true'], { timeoutMs });
    return r.code === 0 && !r.timedOut;
  }

  async function scpUpload(localPath, remotePath) {
    if (!fs.existsSync(localPath)) throw new Error(`local file not found: ${localPath}`);
    const r = await runProcess('scp', [...scpBaseOpts, localPath, `${user}@${host}:${remotePath}`], { timeoutMs: 120000 });
    if (r.spawnError) throw new Error(`scp spawn failed: ${r.spawnError.message || r.spawnError}`);
    if (looksLikeHostKeyError(r.stderr)) throw hostKeyError(knownHosts, host);
    if (r.timedOut) throw new Error('scp upload timed out');
    if (r.code !== 0) throw new Error(`scp upload failed: ${(r.stderr || r.stdout).slice(0, 500)}`);
    return fs.statSync(localPath).size;
  }

  async function scpDownload(remotePath, localPath) {
    const r = await runProcess('scp', [...scpBaseOpts, `${user}@${host}:${remotePath}`, localPath], { timeoutMs: 120000 });
    if (r.spawnError) throw new Error(`scp spawn failed: ${r.spawnError.message || r.spawnError}`);
    if (looksLikeHostKeyError(r.stderr)) throw hostKeyError(knownHosts, host);
    if (r.timedOut) throw new Error('scp download timed out');
    if (r.code !== 0) throw new Error(`scp download failed: ${(r.stderr || r.stdout).slice(0, 500)}`);
    return fs.statSync(localPath).size;
  }

  return { host, port, user, baseOpts, run, check, scpUpload, scpDownload };
}

export default createSsh;
