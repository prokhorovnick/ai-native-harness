# Атрибуция

Скилл `methodologist-skill-creator` — адаптация скилла `skill-creator` из репозитория
[anthropics/claude-plugins-official](https://github.com/anthropics/claude-plugins-official)
(путь `plugins/skill-creator/skills/skill-creator`), лицензия Apache 2.0, автор Anthropic.
Полный текст лицензии — в `LICENSE.txt`.

## Что перенесено без изменений

- `scripts/generate_report.py` — HTML-отчёт по циклу оптимизации описания.
- `eval-viewer/generate_review.py`, `eval-viewer/viewer.html` — страница просмотра результатов.
- `references/schemas.md` — схемы `evals.json`, `grading.json`, `benchmark.json`.

## Что изменено

| Было (Claude Code) | Стало (харнесс, OpenCode) |
|---|---|
| вызов модели через CLI `claude -p` | HTTP-вызов сервера OpenCode: `scripts/oc_client.py` |
| скилл-файл в `.claude/commands/`, чтобы он попал в список скиллов | копия скилла в `<каталог прогона>/.opencode/skills/` — прогон изолирован |
| определение срабатывания по потоку событий CLI | вызов инструмента `skill` в транскрипте сессии OpenCode |
| субагенты `agents/grader.md`, `agents/comparator.md`, `agents/analyzer.md` | промпты в `references/` — их выполняет роль харнесса (субагент или методолог) |
| сборка `.skill` (zip) | каталог скилла копируется в `skills/<имя>/` |
| `quick_validate.py` на PyYAML | разбор frontmatter на стандартной библиотеке |
| просмотр в браузере (`webbrowser.open`) | `--static review.html` — офис без дисплея |
| правки браузера и `~/Downloads` при согласовании набора запросов | согласование набора запросов в переписке, таблицей |
| `aggregate_benchmark.py`: токены читались только из `execution_metrics` | токены читаются из `timing.json` прогона; добавлен `--model`; `runs_per_configuration` считается по факту |

Тексты правил, критериев и промптов переведены на русский и сведены к формату скилла
харнесса: «Когда использовать» → «Когда не использовать» → «Действия» → «Правила» →
«Ограничения».
