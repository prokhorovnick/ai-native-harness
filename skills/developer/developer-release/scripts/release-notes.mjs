#!/usr/bin/env node
// Генерация release notes из Conventional Commits между тегами/коммитами.
// Использование: node release-notes.mjs --from v1.0.0 --to v1.1.0 [--repo path]
import { execFileSync } from 'node:child_process';
import { pathToFileURL } from 'node:url';

const GROUPS = [
  ['feat', 'Новое'],
  ['fix', 'Исправления'],
  ['perf', 'Производительность'],
  ['refactor', 'Рефакторинг'],
  ['docs', 'Документация'],
  ['chore', 'Служебное'],
  ['ci', 'Служебное'],
  ['build', 'Служебное'],
  ['test', 'Служебное'],
  ['style', 'Служебное'],
];
const GROUP_LABEL = Object.fromEntries(GROUPS);
const ORDER = [...new Set(GROUPS.map(([, label]) => label)), 'Прочее'];
const CONVENTIONAL = /^(feat|fix|perf|refactor|docs|chore|ci|build|test|style)(\([^)]+\))?!?:\s+(.+)$/;

export function parseArgs(argv) {
  const opts = { from: null, to: 'HEAD', repo: process.cwd() };
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === '--from' || arg === '--to' || arg === '--repo') {
      const value = argv[i + 1];
      if (value === undefined || value.startsWith('--')) throw new Error(`параметр ${arg} без значения`);
      opts[arg.slice(2)] = value;
      i += 1;
    } else {
      throw new Error(`неизвестный параметр ${arg}`);
    }
  }
  if (!opts.from) throw new Error('нужен параметр --from <tag|sha>');
  return opts;
}

export function collectCommits({ from, to, repo }) {
  const args = ['log', '--no-merges', '--format=%h%x1f%s', `${from}..${to}`];
  const output = execFileSync('git', args, { cwd: repo, encoding: 'utf8' });
  return output.split('\n').filter(Boolean).map((line) => {
    const [sha, subject] = line.split('\x1f');
    const match = subject.match(CONVENTIONAL);
    return { sha, subject, type: match ? match[1] : null, scope: match ? (match[2] || '').slice(1, -1) : '', summary: match ? match[3] : subject };
  });
}

export function renderNotes(commits, { from, to }) {
  const sections = new Map();
  const nonConventional = [];
  for (const commit of commits) {
    const label = commit.type ? (GROUP_LABEL[commit.type] || 'Прочее') : 'Прочее';
    if (!commit.type) nonConventional.push(commit);
    if (!sections.has(label)) sections.set(label, []);
    const prefix = commit.scope ? `**${commit.scope}:** ` : '';
    sections.get(label).push(`- ${prefix}${commit.summary} (${commit.sha})`);
  }
  const lines = [`# Release ${to}`, '', `Изменения от \`${from}\` до \`${to}\`.`];
  if (nonConventional.length) lines.push('', `> Предупреждение: ${nonConventional.length} коммит(ов) без Conventional Commits отнесены в «Прочее».`);
  for (const label of ORDER) {
    const items = sections.get(label);
    if (!items || !items.length) continue;
    lines.push('', `## ${label}`, '', ...items);
  }
  lines.push('');
  return lines.join('\n');
}

function main() {
  try {
    const opts = parseArgs(process.argv.slice(2));
    const commits = collectCommits(opts);
    process.stdout.write(renderNotes(commits, opts));
    return 0;
  } catch (error) {
    process.stderr.write(`release-notes: ${error.message}\n`);
    return 2;
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  process.exitCode = main();
}
