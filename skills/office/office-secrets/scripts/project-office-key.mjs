#!/usr/bin/env node
// Раннер для ПРОЕКТНЫХ секретов хранилища офиса (office-key.mjs читает только user.secrets).
// Ключ берётся только из записи текущего проекта (process.cwd()); записи других проектов не используются.
// Контракт повторяет office-key: значение только в env команды, маскирование stdout/stderr,
// запрет значения в аргументах, запрет чтения хранилища в аргументах, запись в журнал аудита без значений.
// Для git — свои credential.helper и GIT_TERMINAL_PROMPT=0, отказ на -c, --config, --config-env и силовых флагах.
import { execFile } from 'node:child_process';
import { createHash } from 'node:crypto';
import { appendFileSync, readFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { basename, join } from 'node:path';

let KEY_NAME = 'SERVERSPACE_TOKEN';
const sepPre = process.argv.indexOf('--');
if (sepPre > 2 && /^[A-Z][A-Z0-9_]{0,63}$/.test(process.argv[2])) KEY_NAME = process.argv[2];
const AUDIT_PATH = join(homedir(), '.local', 'state', 'office-keys', 'audit.jsonl');

function findProjectSecret(data) {
  const projects = data?.projects;
  if (!projects || typeof projects !== 'object') return null;
  const cwd = process.cwd();
  for (const [encKey, entry] of Object.entries(projects)) {
    let decoded = '';
    if (encKey.startsWith('path_')) {
      try { decoded = Buffer.from(encKey.slice(5), 'base64').toString('utf8'); } catch { decoded = ''; }
    }
    if (decoded !== cwd) continue;
    const v = entry?.secrets?.[KEY_NAME];
    if (typeof v === 'string' && v.length > 0) return v;
  }
  // Ключ чужого проекта не подставляется: проектного ключа для текущего каталога нет.
  return null;
}

function gitProblem(command) {
  for (const raw of command.slice(1)) {
    const arg = String(raw);
    if (arg === '-c' || arg === '--config' || arg.startsWith('--config=') || arg === '--config-env' || arg.startsWith('--config-env=')) {
      return 'конфигурацию git задаёт механизм: параметры -c, --config и --config-env запрещены';
    }
    if (arg === '--force' || arg === '-f' || arg === '--force-with-lease' || arg.startsWith('--force-with-lease=')
      || arg === '--force-if-includes' || arg === '--mirror') {
      return 'силовые операции git запрещены';
    }
  }
  return null;
}

function gitArgs(command, envName) {
  return [
    '-c', 'credential.helper=',
    '-c', `credential.helper=!f() { echo username=x; echo password=$${envName}; }; f`,
    ...command.slice(1),
  ];
}

function buildVariants(value) {
  const set = new Set([value]);
  set.add(encodeURIComponent(value));
  const bytes = Buffer.from(value, 'utf8');
  set.add(bytes.toString('base64'));
  set.add(bytes.toString('base64url'));
  return [...set].filter((i) => i.length > 0).sort((a, b) => b.length - a.length);
}

let secretValue = null;
let variants = [];
function mask(text) {
  let out = String(text ?? '');
  if (!secretValue) return out;
  for (const v of variants) out = out.split(v).join(`[secret:${KEY_NAME}]`);
  return out;
}
function say(stream, text) { stream.write(mask(text) + '\n'); }

async function main() {
  const sepIdx = process.argv.indexOf('--');
  if (sepIdx === -1 || sepIdx + 1 >= process.argv.length) {
    process.stderr.write('fallback-office-key: нет «--» и команды\n');
    return 2;
  }
  const command = process.argv.slice(sepIdx + 1);
  if (sepPre > 2 && /^[A-Z][A-Z0-9_]{0,63}$/.test(process.argv[2])) process.argv.splice(2, 1);
  const joined = command.map((a) => String(a)).join(' ');
  if (joined.includes('.config/openchamber') || joined.includes('audit.jsonl')) {
    process.stderr.write('fallback-office-key: отказ: команда не должна читать хранилище или журнал\n');
    return 2;
  }

  let data;
  try {
    data = JSON.parse(readFileSync(join(homedir(), '.config', 'openchamber', 'environment.json'), 'utf8'));
  } catch (e) {
    process.stderr.write(`fallback-office-key: хранилище недоступно: ${e.code || e.message}\n`);
    return 4;
  }
  secretValue = findProjectSecret(data);
  if (!secretValue) {
    process.stderr.write(`fallback-office-key: проектного ключа ${KEY_NAME} нет\n`);
    return 3;
  }
  variants = buildVariants(secretValue);
  if (command.some((a) => String(a).includes(secretValue))) {
    process.stderr.write('fallback-office-key: отказ: значение ключа в аргументах\n');
    return 2;
  }

  const isGit = basename(String(command[0])) === 'git';
  let args = command.slice(1);
  if (isGit) {
    const refusal = gitProblem(command);
    if (refusal) {
      process.stderr.write(`fallback-office-key: отказ: ${refusal}\n`);
      return 2;
    }
    args = gitArgs(command, KEY_NAME);
  }
  const childEnv = { ...process.env, [KEY_NAME]: secretValue };
  if (isGit) childEnv.GIT_TERMINAL_PROMPT = '0';

  const result = await new Promise((resolve) => {
    const child = execFile(command[0], args, {
      cwd: process.cwd(),
      env: childEnv,
      stdio: ['ignore', 'pipe', 'pipe'],
      maxBuffer: 32 * 1024 * 1024,
      timeout: 120000,
    }, (error, stdout, stderr) => resolve({ error: error || null, stdout: stdout ?? '', stderr: stderr ?? '', code: typeof error?.code === 'number' ? error.code : (error ? 1 : 0) }));
    if (child.stdin) child.stdin.end();
  });

  if (result.stdout) process.stdout.write(mask(result.stdout));
  if (result.stderr) process.stderr.write(mask(result.stderr));
  try {
    appendFileSync(AUDIT_PATH, mask(JSON.stringify({
      ts: new Date().toISOString(),
      session: process.env.OPENCODE_SESSION_ID || null,
      role: 'developer',
      key: KEY_NAME,
      env: KEY_NAME,
      command: joined.slice(0, 500),
      stage: 'child-fallback-project-secret',
      exit: result.code,
      duration_ms: 0,
      tool_sha256: createHash('sha256').update(readFileSync(new URL(import.meta.url))).digest('hex'),
    })) + '\n');
  } catch { /* журнал недоступен — выполнение уже прошло, отказ не ретроактивен */ }
  return result.code;
}

main().then((code) => { process.exitCode = code; }).catch((e) => {
  process.stderr.write(`fallback-office-key: внутренняя ошибка: ${e.message}\n`);
  process.exitCode = 2;
});
