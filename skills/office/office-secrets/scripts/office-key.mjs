#!/usr/bin/env node
// office-key — передача ключа из хранилища офиса в окружение одной команды.
//
// Вызов:
//   node office-key.mjs --as <роль> --key <ИМЯ_КЛЮЧА> [--env <ИМЯ_ПЕРЕМЕННОЙ>] -- <программа> [аргументы…]
//
// Правила:
//   1. Журнал аудита проверяется первым: нет журнала — нет выполнения.
//   2. Значение ключа читается из ~/.config/openchamber/environment.json (user.secrets[ИМЯ]) и попадает
//      только в окружение дочернего процесса. В аргументах командной строки значения нет.
//   3. В выводе (stdout и stderr) значение заменяется на [secret:ИМЯ].
//   4. Каждый вызов, включая отказы, пишет строку в журнал без значений: время, сессия, роль,
//      имя ключа, команда, код возврата.
//
// Коды возврата: 0 — успех; код команды; 2 — отказ по правилам; 3 — ключа нет в хранилище;
// 4 — хранилище недоступно; 5 — журнал аудита недоступен; 6 — не удалось выполнить команду.

import { execFile } from 'node:child_process';
import { createHash } from 'node:crypto';
import { accessSync, appendFileSync, chmodSync, constants, mkdirSync, readFileSync, realpathSync, statSync } from 'node:fs';
import { homedir } from 'node:os';
import { basename, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const STORAGE_PATH = join(homedir(), '.config', 'openchamber', 'environment.json');
const AUDIT_DIR = join(homedir(), '.local', 'state', 'office-keys');
const AUDIT_PATH = join(AUDIT_DIR, 'audit.jsonl');

const ROLE_RE = /^[a-z][a-z0-9-]{0,31}$/;
const NAME_RE = /^[A-Z][A-Z0-9_]{0,63}$/;
const APPROVED_ROLES = ['pm', 'designer', 'developer', 'methodologist', 'meta', 'monitoring', 'reverse-engineer'];

const EXIT_REFUSED = 2;
const EXIT_NO_KEY = 3;
const EXIT_NO_STORAGE = 4;
const EXIT_NO_AUDIT = 5;
const EXIT_SPAWN = 6;

const MAX_OUTPUT = 32 * 1024 * 1024;
const COMMAND_MAX_LEN = 500;

const USAGE = [
  'использование:',
  '  node office-key.mjs --as <роль> --key <ИМЯ_КЛЮЧА> [--env <ИМЯ_ПЕРЕМЕННОЙ>] -- <программа> [аргументы…]',
  'примеры:',
  '  node office-key.mjs --as methodologist --key GIT_TOKEN -- git push origin main',
  '  node office-key.mjs --as developer --key VAULT_ROOT_TOKEN --env VAULT_TOKEN -- vault kv get secret/<путь>',
].join('\n');

const started = Date.now();
const ctx = {
  role: null,
  key: null,
  env: null,
  command: null,
  stage: 'usage',
  exit: EXIT_REFUSED,
};
let secretValue = null;
let variants = [];
let toolSha = null;

function toolSha256() {
  if (toolSha === null) {
    toolSha = createHash('sha256').update(readFileSync(fileURLToPath(import.meta.url))).digest('hex');
  }
  return toolSha;
}

// Производные формы значения (URL-кодирование, base64) маскируются вместе с самим значением.
function buildVariants(value) {
  const set = new Set([value]);
  set.add(encodeURIComponent(value));
  const bytes = Buffer.from(value, 'utf8');
  set.add(bytes.toString('base64'));
  set.add(bytes.toString('base64url'));
  return [...set].filter((item) => item.length > 0).sort((a, b) => b.length - a.length);
}

function mask(text) {
  if (text === null || text === undefined) return '';
  let out = String(text);
  if (!secretValue || !ctx.key) return out;
  const replacement = `[secret:${ctx.key}]`;
  for (const variant of variants) out = out.split(variant).join(replacement);
  return out;
}

function say(stream, text) {
  stream.write(mask(text) + '\n');
}

function auditCommand(argv) {
  if (!Array.isArray(argv)) return null;
  return argv.map((arg) => String(arg)).join(' ').replace(/[\u0000-\u001f\u007f]/g, ' ').slice(0, COMMAND_MAX_LEN);
}

function audit() {
  const record = {
    ts: new Date().toISOString(),
    session: process.env.OPENCODE_SESSION_ID || null,
    role: ctx.role,
    key: ctx.key,
    env: ctx.env,
    command: ctx.command,
    stage: ctx.stage,
    exit: ctx.exit,
    duration_ms: Date.now() - started,
    tool_sha256: toolSha256(),
  };
  try {
    appendFileSync(AUDIT_PATH, mask(JSON.stringify(record)) + '\n', { mode: 0o600 });
    return true;
  } catch (error) {
    process.stderr.write(mask(`office-key: журнал аудита не записан: ${error.code || error.message}`) + '\n');
    return false;
  }
}

function finish(code) {
  ctx.exit = code;
  audit();
  return code;
}

// Журнал проверяется до чтения ключа: использование ключа без записи в журнал невозможно.
function journalReady() {
  try {
    mkdirSync(AUDIT_DIR, { recursive: true, mode: 0o700 });
    const dir = statSync(AUDIT_DIR);
    if (!dir.isDirectory()) return `${AUDIT_DIR} не является каталогом`;
    // Лишние биты (группа, остальные) снимаются; урезанные права владельца не «дочиняются», а дают отказ.
    if (((dir.mode & 0o777) & ~0o700) !== 0) chmodSync(AUDIT_DIR, 0o700);
    accessSync(AUDIT_DIR, constants.W_OK | constants.X_OK);
  } catch (error) {
    return `каталог журнала недоступен (${AUDIT_DIR}): ${error.code || error.message}`;
  }
  try {
    const file = statSync(AUDIT_PATH);
    if (!file.isFile()) return `${AUDIT_PATH} не является файлом`;
    if (((file.mode & 0o777) & ~0o600) !== 0) chmodSync(AUDIT_PATH, 0o600);
    accessSync(AUDIT_PATH, constants.W_OK);
  } catch (error) {
    if (error.code !== 'ENOENT') return `файл журнала недоступен для записи (${AUDIT_PATH}): ${error.code || error.message}`;
  }
  return null;
}

function parseArgs(argv) {
  const options = {};
  const names = ['--as', '--key', '--env'];
  let separator = false;
  let index = 0;
  for (; index < argv.length; index += 1) {
    const arg = argv[index];
    if (arg === '--') {
      separator = true;
      index += 1;
      break;
    }
    if (!names.includes(arg)) return { error: `неизвестный параметр «${arg}»` };
    if (Object.prototype.hasOwnProperty.call(options, arg)) return { error: `параметр ${arg} указан дважды` };
    const value = argv[index + 1];
    if (value === undefined || value === '--') return { error: `параметр ${arg} без значения` };
    options[arg] = value;
    index += 1;
  }
  if (!separator) return { error: 'нет разделителя «--» перед командой' };
  const command = argv.slice(index);
  if (command.length === 0) return { error: 'команда после «--» не указана' };
  return { options, command };
}

function readKey(name) {
  let raw;
  try {
    raw = readFileSync(STORAGE_PATH, 'utf8');
  } catch (error) {
    return { error: `хранилище офиса недоступно (${STORAGE_PATH}): ${error.code || error.message}` };
  }
  let data;
  try {
    data = JSON.parse(raw);
  } catch (error) {
    return { error: `хранилище офиса не разобрано (${STORAGE_PATH}): ${error.message}` };
  }
  const secrets = data?.user?.secrets;
  if (!secrets || typeof secrets !== 'object') {
    return { error: `в хранилище офиса нет раздела user.secrets (${STORAGE_PATH})` };
  }
  const value = secrets[name];
  if (typeof value !== 'string' || value.length === 0) return { missing: true };
  return { value };
}

function argvProblem(command, value) {
  for (const raw of command) {
    const arg = String(raw);
    if (arg.includes(value)) return 'значение ключа не должно быть в аргументах команды';
    if (arg.includes('.config/openchamber')) return 'команда не должна читать хранилище офиса';
    if (arg.includes('office-keys/audit.jsonl')) return 'журнал аудита читается без ключа';
  }
  return null;
}

function gitProblem(command) {
  for (const raw of command.slice(1)) {
    const arg = String(raw);
    if (arg === '-c' || arg === '--config' || arg.startsWith('--config=') || arg === '--config-env' || arg.startsWith('--config-env=')) {
      return 'конфигурацию git задаёт механизм: параметры -c, --config и --config-env запрещены';
    }
    if (
      arg === '--force' ||
      arg === '-f' ||
      arg === '--force-with-lease' ||
      arg.startsWith('--force-with-lease=') ||
      arg === '--force-if-includes' ||
      arg === '--mirror'
    ) {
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

function run(program, args, env) {
  return new Promise((resolve) => {
    const child = execFile(
      program,
      args,
      { cwd: process.cwd(), env, stdio: ['ignore', 'pipe', 'pipe'], maxBuffer: MAX_OUTPUT },
      (error, stdout, stderr) => {
        resolve({ error: error || null, stdout: stdout ?? '', stderr: stderr ?? '' });
      },
    );
    if (child.stdin) child.stdin.end();
  });
}

function usageRefusal(reason) {
  ctx.stage = 'usage';
  say(process.stderr, `office-key: отказ: ${reason}`);
  say(process.stderr, USAGE);
  return finish(EXIT_REFUSED);
}

async function main() {
  const argv = process.argv.slice(2);
  ctx.command = auditCommand(argv);

  const auditProblem = journalReady();
  if (auditProblem) {
    process.stderr.write(`office-key: журнал аудита недоступен: ${auditProblem}\n`);
    return EXIT_NO_AUDIT;
  }

  const parsed = parseArgs(argv);
  if (parsed.error) return usageRefusal(parsed.error);
  const { options, command } = parsed;
  ctx.command = auditCommand(command);

  const role = options['--as'];
  if (role === undefined) return usageRefusal('не указан --as <роль>');
  if (!ROLE_RE.test(role)) return usageRefusal(`роль «${role}» не похожа на имя роли`);
  ctx.role = role;

  const key = options['--key'];
  if (key === undefined) return usageRefusal('не указан --key <ИМЯ_КЛЮЧА>');
  if (!NAME_RE.test(key)) return usageRefusal(`имя ключа «${key}» не проходит проверку шаблоном`);
  ctx.key = key;

  const envName = options['--env'] === undefined ? key : options['--env'];
  if (!NAME_RE.test(envName)) return usageRefusal(`имя переменной «${envName}» не проходит проверку шаблоном`);
  ctx.env = envName;

  if (!APPROVED_ROLES.includes(role)) {
    say(process.stderr, `office-key: предупреждение: роль «${role}» не входит в утверждённый состав`);
  }

  const stored = readKey(key);
  if (stored.error) {
    ctx.stage = 'storage';
    say(process.stderr, `office-key: ${stored.error}`);
    return finish(EXIT_NO_STORAGE);
  }
  if (stored.missing) {
    ctx.stage = 'no-key';
    say(process.stderr, `office-key: ключа ${key} нет в хранилище офиса`);
    return finish(EXIT_NO_KEY);
  }
  secretValue = stored.value;
  variants = buildVariants(secretValue);

  const argvRefusal = argvProblem(command, secretValue);
  if (argvRefusal) {
    ctx.stage = 'refused';
    say(process.stderr, `office-key: отказ: ${argvRefusal}`);
    return finish(EXIT_REFUSED);
  }

  const isGit = basename(String(command[0])) === 'git';
  let args = command.slice(1);
  if (isGit) {
    const refusal = gitProblem(command);
    if (refusal) {
      ctx.stage = 'refused';
      say(process.stderr, `office-key: отказ: ${refusal}`);
      return finish(EXIT_REFUSED);
    }
    args = gitArgs(command, envName);
  }

  const env = { ...process.env, [envName]: secretValue };
  if (isGit) env.GIT_TERMINAL_PROMPT = '0';

  const result = await run(String(command[0]), args, env);

  let code = 0;
  if (result.error) {
    const error = result.error;
    const errno = typeof error.code === 'string' ? error.code : null;
    if (errno === 'ENOENT' || errno === 'EACCES' || errno === 'EPERM') {
      ctx.stage = 'spawn';
      say(process.stderr, `office-key: не удалось запустить «${command[0]}»: ${errno}`);
      return finish(EXIT_SPAWN);
    }
    if (errno === 'ERR_CHILD_PROCESS_STDIO_MAXBUFFER') {
      ctx.stage = 'spawn';
      say(process.stderr, `office-key: вывод команды превысил ${MAX_OUTPUT} байт`);
      return finish(EXIT_SPAWN);
    }
    if (error.signal) {
      ctx.stage = 'spawn';
      say(process.stderr, `office-key: команда прервана сигналом ${error.signal}`);
      return finish(EXIT_SPAWN);
    }
    code = typeof error.code === 'number' ? error.code : 1;
  }

  ctx.stage = 'child';
  if (result.stdout) process.stdout.write(mask(result.stdout));
  if (result.stderr) process.stderr.write(mask(result.stderr));
  return finish(code);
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
    say(process.stderr, `office-key: внутренняя ошибка: ${error.message}`);
    process.exitCode = finish(EXIT_REFUSED);
  });
}
