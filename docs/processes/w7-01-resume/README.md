# Возобновление W7.01 и W7.02 на модели minimax/MiniMax-M3.1-Flash

Состояние на 2026-12-26T19:30Z: `../w7-01-triggers.md`, `../w7-02-regression.md`, `../w7-07-report.md`.
Оба провайдера модели исчерпали лимиты (`zai` — до 2026-12-29 19:11:53, `minimax` — лимит тарифного плана).

## Условия

- Сессия-владелец — дочерняя для сессии агента, создаётся в общем каталоге (например `/tmp/opencode/w7/root`); прогоны — её дочерние сессии. Отдельные сессии не создаются.
- Окружение прогона: `HARNESS_RUN_PARENT_ID=<id владельца> HARNESS_RUN_ROOT=<каталог владельца>`.
- Владелец создаётся через инструмент `openchamber` (`session.create`, `ownWork: true`, `directory`, `model: minimax/MiniMax-M3.1-Flash`).

## Порядок

1. **Неизмеренные запросы.** `python3 -B /tmp/opencode/w7/topup_runs.py` с `HARNESS_TOPUP_BASE=/tmp/opencode/runs/w7-triggers-m31-all HARNESS_TOPUP_R4=/tmp/opencode/runs/w7-triggers-m31-all-r4 HARNESS_RUN_ROOT=... HARNESS_RUN_PARENT_ID=...` — запросы без чистого прогона и с одним чистым прогоном получают недостающие.
2. **Четвёртый раунд границ.** `python3 -B /tmp/opencode/w7/apply_round4_new.py` (проверка бюджетов, `check_skills.py`, коммит, публикация, `r4-sets.txt`, маркер `round4-applied`); затем `bash /tmp/opencode/w7/driver_m31_root.sh` — наборы изменённых скиллов по два прогона, добор, сравнение явного применения, C01, сценарии PM и S01 ×3.
3. **Сводки.** `w7_01_root_report.py`, `merge_reports.py`, `python3 tests/run_coverage.py --scenarios-report /tmp/opencode/runs/w7-02-merged/report.json --out docs/processes/w7-02-coverage.json --update`, `tick_ids.py`.
4. **Отчёты.** Обновить `w7-01-triggers.md`, `w7-02-regression.md`, `w7-06-inventory.md`, `w7-07-report.md`; при прохождении приёмки — тег и проверка установки по тегу.

## Заметки

- `driver_m31_all.sh` — полный прогон 32 наборов со всеми скиллами: `--context all --profile skill-only --stop-after-skills 1`, 16 потоков.
- `child_failures.py <каталог> <HH:MM>` — guard: сессии `zai`, отдельные сессии и отказы дочерних агентов по квоте `zai` в каталоге прогона.
- `quota_check.py` — признак ограничения провайдера в файлах шага; шаг ждёт 10 минут и повторяется.
- Исходные результаты: `../w7-01-runs/` (при очистке `/tmp` восстановить их в `/tmp/opencode/runs/`).
