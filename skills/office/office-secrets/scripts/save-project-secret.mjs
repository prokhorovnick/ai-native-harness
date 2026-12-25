#!/usr/bin/env node
// save-project-secret — надёжно сохранить проектный секрет в постоянное хранилище офиса.
//
// Вызов (значение приходит только через переменную окружения, не в аргументах):
//   node save-project-secret.mjs --key ZEPHYR_GIT_TOKEN
//   node save-project-secret.mjs --key ZEPHYR_GIT_TOKEN --env MY_VALUE
//   node save-project-secret.mjs --key ZEPHYR_GIT_TOKEN --project <каталог проекта>
//   node save-project-secret.mjs --key ZEPHYR_GIT_TOKEN --file /path/to/environment.json
//
// Проектный ключ читает `project-office-key.mjs`: запись `projects["path_" + base64(каталог проекта)].secrets[ИМЯ]`.
// Ключ привязан к каталогу проекта: чтение из другого каталога его не получит.
// Запись атомарная: временный файл 0600 в том же каталоге, fsync, rename. Значение не печатается.
// Коды возврата: 0 — сохранено; 2 — ошибка аргументов или значения; 4 — хранилище недоступно.

import { closeSync, fsyncSync, mkdirSync, openSync, readFileSync, realpathSync, renameSync, unlinkSync, writeFileSync, chmodSync } from 'node:fs';
import { homedir } from 'node:os';
import { dirname, join, resolve } from 'node:path';

const DEFAULT_STORAGE = join(homedir(), '.config', 'openchamber', 'environment.json');
const NAME_RE = /^[A-Z][A-Z0-9_]{0,63}$/;
const EXIT_REFUSED = 2;
const EXIT_STORAGE = 4;

function parseArgs(argv) {
  const options = { key: null, env: null, file: DEFAULT_STORAGE, project: process.cwd() };
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (!['--key', '--env', '--file', '--project'].includes(arg)) return { error: `неизвестный параметр «${arg}»` };
    const value = argv[i + 1];
    if (value === undefined || value.startsWith('--')) return { error: `параметр ${arg} без значения` };
    if (arg === '--key') options.key = value;
    if (arg === '--env') options.env = value;
    if (arg === '--file') options.file = value;
    if (arg === '--project') options.project = value;
    i += 1;
  }
  if (!options.key) return { error: 'нужен параметр --key' };
  if (!NAME_RE.test(options.key)) return { error: 'имя ключа должно совпадать с ^[A-Z][A-Z0-9_]{0,63}$' };
  if (!options.env) options.env = options.key;
  return { options };
}

function fail(code, message) {
  process.stderr.write(`save-project-secret: ${message}\n`);
  return code;
}

function main() {
  const parsed = parseArgs(process.argv.slice(2));
  if (parsed.error) return fail(EXIT_REFUSED, parsed.error);
  const { key, env, file } = parsed.options;
  const value = process.env[env];
  if (typeof value !== 'string' || value.length === 0) {
    return fail(EXIT_REFUSED, `переменная окружения ${env} пуста или не задана`);
  }
  let project;
  try {
    project = realpathSync(resolve(parsed.options.project));
  } catch (error) {
    return fail(EXIT_REFUSED, `каталог проекта недоступен: ${error.message}`);
  }
  const encKey = `path_${Buffer.from(project, 'utf8').toString('base64')}`;
  let data = { version: 1, user: { secrets: {} }, projects: {} };
  try {
    const raw = readFileSync(file, 'utf8');
    data = JSON.parse(raw);
    if (!data || typeof data !== 'object' || Array.isArray(data)) throw new Error('корень не объект');
  } catch (error) {
    if (error.code !== 'ENOENT') return fail(EXIT_STORAGE, `хранилище ${file} недоступно или не разобрано: ${error.message}`);
  }
  if (!data.user || typeof data.user !== 'object' || Array.isArray(data.user)) data.user = {};
  if (!data.user.secrets || typeof data.user.secrets !== 'object' || Array.isArray(data.user.secrets)) data.user.secrets = {};
  if (!data.projects || typeof data.projects !== 'object' || Array.isArray(data.projects)) data.projects = {};
  if (!data.version) data.version = 1;
  const entry = data.projects[encKey] && typeof data.projects[encKey] === 'object' ? data.projects[encKey] : {};
  if (!entry.secrets || typeof entry.secrets !== 'object' || Array.isArray(entry.secrets)) entry.secrets = {};
  entry.secrets[key] = value;
  data.projects[encKey] = entry;
  const directory = dirname(file);
  const temporary = join(directory, `.environment-${process.pid}-${Date.now()}.tmp`);
  try {
    mkdirSync(directory, { recursive: true, mode: 0o700 });
    const fd = openSync(temporary, 'w', 0o600);
    try {
      writeFileSync(fd, `${JSON.stringify(data, null, 2)}\n`, 'utf8');
      fsyncSync(fd);
    } finally {
      closeSync(fd);
    }
    chmodSync(temporary, 0o600);
    renameSync(temporary, file);
    try { chmodSync(file, 0o600); } catch { /* права уже 0600 при создании */ }
    const check = JSON.parse(readFileSync(file, 'utf8'));
    if (check?.projects?.[encKey]?.secrets?.[key] !== value) return fail(EXIT_STORAGE, 'обратное чтение не совпало');
    if (check?.user?.secrets?.[key] !== undefined) return fail(EXIT_STORAGE, 'глобальный ключ с тем же именем не должен появляться');
  } catch (error) {
    try { unlinkSync(temporary); } catch { /* временный файл мог не создаться */ }
    return fail(EXIT_STORAGE, `не удалось записать ${file}: ${error.message}`);
  }
  process.stdout.write(`save-project-secret: ${key} сохранён (${Buffer.byteLength(value, 'utf8')} байт) для проекта ${project} в ${file} (0600)\n`);
  return 0;
}

process.exitCode = main();
