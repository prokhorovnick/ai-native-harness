// Тест чистых функций формата тега обёртки: без сети, без ключа, без запуска обёртки.
// Запуск: node skills/pm-openchamber/scripts/tag-format.test.mjs
import assert from 'node:assert/strict';
import { tagFormatError, isRealTagDate, hasTagSuffix } from './office-secret.mjs';

const valid = [
  'v2026-12-19',
  'v2026-12-18',
  'v2026-12-19-macos',
  'v2026-12-19-macos-skill',
  'v2026-12-19-a-b-c',
];

const invalidFormat = [
  'v2026-12-19-',
  'v2026-12-19-Macos',
  'v2026-12-19-macos_1',
  'v2026-12-19-mac os',
  'v2026-12-19-a/b',
  'v2026-12-19-a..b',
  'v2026-12-19-a.lock',
  'v2026-12-19--a',
  'v2026-12-19-1abc',
  'v2026-12-19-a-b-c-d',
  'v2026-12-19-aaaaaaaaaaaaaaaa-bbbbbbbbbbbbbbbb-cccccccccccccccc',
  'v2026-12-19-привет',
  '2026-12-19-macos',
];

const invalidDate = ['v2026-13-45-macos'];

let failures = 0;
const fail = (message) => {
  failures += 1;
  console.error(`FAIL: ${message}`);
};

for (const tag of valid) {
  const error = tagFormatError(tag);
  if (error !== null) fail(`${tag} отклонён: ${error}`);
  if (!isRealTagDate(tag)) fail(`${tag}: дата не разобрана`);
}

for (const tag of invalidFormat) {
  if (tagFormatError(tag) === null) fail(`${tag} принят, хотя формат неверный`);
}

for (const tag of invalidDate) {
  if (tagFormatError(tag) !== null || isRealTagDate(tag)) fail(`${tag} принят, хотя такой даты нет в календаре`);
}

assert.equal(hasTagSuffix('v2026-12-19'), false);
assert.equal(hasTagSuffix('v2026-12-19-macos'), true);

if (failures > 0) {
  console.error(`Провалено проверок: ${failures}`);
  process.exitCode = 1;
} else {
  console.log(`ОК: валидных ${valid.length}, отклонённых по формату ${invalidFormat.length}, по дате ${invalidDate.length}`);
}
