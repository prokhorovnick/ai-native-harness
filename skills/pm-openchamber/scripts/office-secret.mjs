#!/usr/bin/env node
// office-secret — обёртка доступа к ключам хранилища офиса без карточки.
//
// Установленная копия: /home/openchamber/.local/share/office-secrets/office-secret (режим 0700).
// Вызов: office-secret <операция> --as <роль> [параметры]
//
// Операции первой версии:
//   git-push --repo ai-native-harness --branch main [--tag vГГГГ-ММ-ДД[-<суффикс>]]
//   github-check
//
// Правила:
//   1. Сама читает ~/.config/openchamber/environment.json и берёт значение по имени ключа.
//      Агенту ни файл, ни значение не передаются.
//   2. Выполняет только операции из фиксированного списка: запуск через execFile без оболочки,
//      параметры проверяются по шаблонам.
//   3. Ключ попадает только в окружение дочернего процесса (git) или в заголовок HTTP-запроса.
//      В аргументах командной строки значения нет.
//   4. В выводе (stdout и stderr) значение заменяется на [secret:ИМЯ].
//   5. Пишет строку аудита в /home/openchamber/.local/share/office-secrets/audit.jsonl (0600).
//
// Коды возврата: 0 — успех; 2 — отказ по правилам; 3 — ключа нет в хранилище;
// иначе — код дочернего процесса (для github-check при ошибке API — 1).

import { execFile } from 'node:child_process';
import { createHash } from 'node:crypto';
import { appendFileSync, constants, readFileSync, realpathSync, statSync, accessSync } from 'node:fs';
import { homedir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const AUDIT_DIR = '/home/openchamber/.local/share/office-secrets';
const AUDIT_PATH = join(AUDIT_DIR, 'audit.jsonl');
const STORAGE_PATH = join(homedir(), '.config', 'openchamber', 'environment.json');

const REPOS = {
  'ai-native-harness': {
    dir: '/data/projects/ai-native-harness',
    remote: 'https://github.com/prokhorovnick/ai-native-harness.git',
  },
};
const BRANCHES = ['main'];
const OPERATION_KEYS = { 'git-push': 'GIT_TOKEN', 'github-check': 'GIT_TOKEN' };

const BRANCH_RE = /^[A-Za-z0-9._/-]{1,100}$/;
const TAG_RE = /^v\d{4}-\d{2}-\d{2}(-[a-z][a-z0-9]{0,15}){0,3}$/;
const TAG_MAX_LEN = 40;
const ROLE_RE = /^[A-Za-z0-9_-]{1,40}$/;

// Чистые функции формата тега — их проверяет отдельный тест без сети и без ключа.
export function tagFormatError(tag) {
  if (typeof tag !== 'string') return 'тег не строка';
  if (tag.length > TAG_MAX_LEN) return `тег длиннее ${TAG_MAX_LEN} символов`;
  if (!TAG_RE.test(tag)) return 'тег не соответствует формату vГГГГ-ММ-ДД или vГГГГ-ММ-ДД-<суффикс>';
  return null;
}

export function isRealTagDate(tag) {
  const datePart = tag.slice(1, 11);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(datePart)) return false;
  const [y, m, d] = datePart.split('-').map(Number);
  const date = new Date(Date.UTC(y, m - 1, d));
  return date.getUTCFullYear() === y && date.getUTCMonth() === m - 1 && date.getUTCDate() === d;
}

export function hasTagSuffix(tag) {
  return tag.length > 11;
}

const EXIT_OK = 0;
const EXIT_REFUSED = 2;
const EXIT_NO_KEY = 3;
const EXIT_API_ERROR = 1;

const USAGE = [
  'использование:',
  '  office-secret git-push --as <роль> --repo ai-native-harness --branch main [--tag vГГГГ-ММ-ДД[-<суффикс>]]',
  '  office-secret github-check --as <роль>',
].join('\n');

const started = Date.now();
const ctx = {
  session: process.env.OPENCODE_SESSION_ID || null,
  declared_role: null,
  key: null,
  operation: null,
  target: null,
  exit: EXIT_REFUSED,
};
let secretValue = null;
let wrapperSha = null;

function wrapperSha256() {
  if (wrapperSha === null) {
    const own = fileURLToPath(import.meta.url);
    wrapperSha = createHash('sha256').update(readFileSync(own)).digest('hex');
  }
  return wrapperSha;
}

function mask(text) {
  if (text === null || text === undefined) return '';
  let out = String(text);
  if (secretValue && ctx.key) out = out.split(secretValue).join(`[secret:${ctx.key}]`);
  return out;
}

function say(stream, text) {
  stream.write(mask(text) + '\n');
}

function refuse(reason) {
  say(process.stderr, `office-secret: отказ: ${reason}`);
  return finish(EXIT_REFUSED);
}

function audit() {
  const record = {
    ts: new Date().toISOString(),
    session: ctx.session,
    declared_role: ctx.declared_role,
    key: ctx.key,
    operation: ctx.operation,
    target: ctx.target,
    exit: ctx.exit,
    duration_ms: Date.now() - started,
    wrapper_sha256: wrapperSha256(),
  };
  try {
    appendFileSync(AUDIT_PATH, JSON.stringify(record) + '\n', { mode: 0o600 });
    return true;
  } catch (error) {
    say(process.stderr, `office-secret: аудит не записан: ${error.code || error.message}`);
    return false;
  }
}

function finish(code) {
  ctx.exit = code;
  audit();
  return code;
}

function parseArgs(argv, allowed) {
  const values = {};
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (!arg.startsWith('--')) return { error: `неожиданный аргумент «${arg}»` };
    if (!allowed.includes(arg)) return { error: `параметр ${arg} не поддерживается` };
    if (Object.prototype.hasOwnProperty.call(values, arg)) return { error: `параметр ${arg} указан дважды` };
    const value = argv[i + 1];
    if (value === undefined || value.startsWith('--')) return { error: `параметр ${arg} без значения` };
    values[arg] = value;
    i += 1;
  }
  return { values };
}

function auditTag(tag) {
  return String(tag).replace(/[\u0000-\u001f\u007f]/g, '').slice(0, 60);
}

function readKey(name) {
  let raw;
  try {
    raw = readFileSync(STORAGE_PATH, 'utf8');
  } catch {
    return null;
  }
  let data;
  try {
    data = JSON.parse(raw);
  } catch {
    return null;
  }
  const value = data?.user?.secrets?.[name];
  return typeof value === 'string' && value.length > 0 ? value : null;
}

function run(cmd, args, options = {}) {
  return new Promise((resolve) => {
    execFile(cmd, args, { maxBuffer: 8 * 1024 * 1024, ...options }, (error, stdout, stderr) => {
      resolve({
        code: error && typeof error.code === 'number' ? error.code : error ? 1 : 0,
        stdout: stdout ?? '',
        stderr: stderr ?? (error ? String(error.message) : ''),
      });
    });
  });
}

async function git(dir, args, options = {}) {
  return run('git', ['-C', dir, ...args], options);
}

function auditDirReady() {
  try {
    if (!statSync(AUDIT_DIR).isDirectory()) return 'каталог аудита не является каталогом';
    accessSync(AUDIT_DIR, constants.W_OK | constants.X_OK);
  } catch {
    return `каталог аудита недоступен (${AUDIT_DIR}) — обёртка не установлена`;
  }
  try {
    accessSync(AUDIT_PATH, constants.W_OK);
  } catch (error) {
    if (error.code !== 'ENOENT') return `файл аудита недоступен для записи (${AUDIT_PATH})`;
  }
  return null;
}

async function githubCheck() {
  let response;
  try {
    response = await fetch('https://api.github.com/user', {
      headers: {
        Authorization: `Bearer ${secretValue}`,
        Accept: 'application/vnd.github+json',
        'User-Agent': 'office-secret',
        'X-GitHub-Api-Version': '2022-11-28',
      },
    });
  } catch (error) {
    say(process.stderr, `office-secret: запрос к api.github.com не выполнен: ${error.message}`);
    return finish(EXIT_API_ERROR);
  }
  if (!response.ok) {
    say(process.stderr, `office-secret: api.github.com ответил статусом ${response.status}`);
    return finish(EXIT_API_ERROR);
  }
  let body;
  try {
    body = await response.json();
  } catch {
    say(process.stderr, 'office-secret: ответ api.github.com не разобран');
    return finish(EXIT_API_ERROR);
  }
  process.stdout.write(JSON.stringify({ login: body?.login ?? null }) + '\n');
  return finish(EXIT_OK);
}

async function gitPush(values) {
  const repo = REPOS[values['--repo']];
  const branch = values['--branch'];
  const tag = values['--tag'];

  ctx.target = `ai-native-harness:${branch}${tag === undefined ? '' : `+${auditTag(tag)}`}`;

  if (tag !== undefined) {
    const formatError = tagFormatError(tag);
    if (formatError) return refuse(`тег «${auditTag(tag)}»: ${formatError}`);
    if (!isRealTagDate(tag)) return refuse(`в теге «${auditTag(tag)}» нет такой даты в календаре`);
  }

  try {
    if (!statSync(repo.dir).isDirectory()) return refuse(`каталог ${repo.dir} не найден`);
  } catch {
    return refuse(`каталог ${repo.dir} не найден`);
  }
  const inside = await git(repo.dir, ['rev-parse', '--git-dir']);
  if (inside.code !== 0) return refuse(`${repo.dir} не является репозиторием git`);

  const remote = await git(repo.dir, ['remote', 'get-url', 'origin']);
  if (remote.code !== 0 || remote.stdout.trim() !== repo.remote) {
    return refuse(`адрес origin в ${repo.dir} не совпадает с ${repo.remote}`);
  }

  const branchRef = await git(repo.dir, ['rev-parse', '--verify', '--quiet', `refs/heads/${branch}`]);
  if (branchRef.code !== 0) return refuse(`ветки ${branch} нет локально`);

  if (tag !== undefined && !hasTagSuffix(tag)) {
    const dateTagRef = await git(repo.dir, ['rev-parse', '--verify', '--quiet', `refs/tags/${tag}`]);
    if (dateTagRef.code === 0 && dateTagRef.stdout.trim() !== branchRef.stdout.trim()) {
      say(process.stderr, 'office-secret: тег на эту дату уже существует и указывает на другой коммит — используйте суффикс');
    }
  }

  if (tag !== undefined) {
    const tagRef = await git(repo.dir, ['rev-parse', '--verify', '--quiet', `refs/tags/${tag}`]);
    if (tagRef.code !== 0) return refuse(`тега ${tag} нет локально`);
    const ancestor = await git(repo.dir, ['merge-base', '--is-ancestor', `refs/tags/${tag}`, `refs/heads/${branch}`]);
    if (ancestor.code !== 0) return refuse(`тег ${tag} не входит в ветку ${branch}`);
  }

  const notReady = auditDirReady();
  if (notReady) return refuse(notReady);

  const value = readKey(ctx.key);
  if (value === null) {
    say(process.stderr, `office-secret: ключ ${ctx.key} не найден в хранилище офиса`);
    return finish(EXIT_NO_KEY);
  }
  secretValue = value;

  const args = [
    '-C', repo.dir,
    '-c', 'credential.helper=',
    '-c', 'credential.helper=!f() { echo username=x; echo password=$GIT_TOKEN; }; f',
    'push', 'origin', branch,
  ];
  if (tag !== undefined) args.push(`refs/tags/${tag}`);

  const result = await run('git', args, {
    env: { ...process.env, GIT_TOKEN: secretValue, GIT_TERMINAL_PROMPT: '0' },
  });
  if (result.stdout) process.stdout.write(mask(result.stdout));
  if (result.stderr) process.stderr.write(mask(result.stderr));
  return finish(result.code);
}

async function main() {
  const argv = process.argv.slice(2);
  const operation = argv[0];
  ctx.operation = typeof operation === 'string' ? operation.slice(0, 40) : null;

  if (!operation || !Object.prototype.hasOwnProperty.call(OPERATION_KEYS, operation)) {
    say(process.stderr, `office-secret: отказ: неизвестная операция «${operation ?? ''}»`);
    say(process.stderr, USAGE);
    return finish(EXIT_REFUSED);
  }
  ctx.key = OPERATION_KEYS[operation];

  const allowed = operation === 'git-push'
    ? ['--as', '--repo', '--branch', '--tag']
    : ['--as'];
  const parsed = parseArgs(argv.slice(1), allowed);
  if (parsed.error) return refuse(parsed.error);
  const values = parsed.values;

  if (values['--as'] === undefined) return refuse('не указан --as <роль>');
  if (!ROLE_RE.test(values['--as'])) return refuse(`роль «${values['--as']}» не похожа на имя роли`);
  ctx.declared_role = values['--as'];

  if (operation === 'github-check') {
    ctx.target = 'api.github.com/user';
    const notReady = auditDirReady();
    if (notReady) return refuse(notReady);
    const value = readKey(ctx.key);
    if (value === null) {
      say(process.stderr, `office-secret: ключ ${ctx.key} не найден в хранилище офиса`);
      return finish(EXIT_NO_KEY);
    }
    secretValue = value;
    return githubCheck();
  }

  if (values['--repo'] === undefined) return refuse('не указан --repo');
  if (values['--branch'] === undefined) return refuse('не указан --branch');
  if (!Object.prototype.hasOwnProperty.call(REPOS, values['--repo'])) {
    return refuse(`репозиторий «${values['--repo']}» не входит в разрешённый список`);
  }
  const branch = values['--branch'];
  if (branch.startsWith('-') || !BRANCH_RE.test(branch)) return refuse(`ветка «${branch}» не проходит проверку шаблоном`);
  if (!BRANCHES.includes(branch)) return refuse(`ветка «${branch}» не входит в разрешённый список`);

  return gitPush(values);
}

const isMain = (() => {
  if (!process.argv[1]) return false;
  try {
    return realpathSync(process.argv[1]) === fileURLToPath(import.meta.url);
  } catch {
    return false;
  }
})();

if (isMain) {
  main().then((code) => {
    process.exitCode = code;
  }).catch((error) => {
    say(process.stderr, `office-secret: внутренняя ошибка: ${error.message}`);
    process.exitCode = finish(EXIT_REFUSED);
  });
}
