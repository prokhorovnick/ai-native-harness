# Возобновление W7.01 и W7.02 на модели minimax/MiniMax-M3.1-Flash

Состояние на 2026-12-26T21:40Z: `../w7-01-triggers.md`, `../w7-02-regression.md`, `../w7-07-report.md`.

## Условия

- Сессия-владелец — дочерняя для сессии агента, в общем каталоге; прогоны — её дочерние сессии. Отдельные сессии не создаются.
- Окружение прогона: `HARNESS_RUN_PARENT_ID=<id владельца> HARNESS_RUN_ROOT=<каталог владельца>`.
- Сценарии с запрещённым инструментом (S01) требуют каталог с плагином отказа, которому пользователь дал доверие в OpenChamber: сервер не перечитывает плагины уже открытого каталога, а новый каталог с плагином без доверия не открывает. Перед прогоном раннер проверяет плагин пробным вызовом `execute` и без отказа помечает прогон как инфраструктурный сбой.

## Порядок

1. **Триггерные наборы на итоговой конфигурации.** `python3 -B tests/run_trigger_evals.py --model minimax/MiniMax-M3.1-Flash --out <каталог> --root <каталог владельца> --context all --profile skill-only --jobs 16 --runs 2 --timeout 180 --attempts 2 --stop-after-skills 1 [--no-prepare] --only <список> --exact`. Флаг `--no-prepare` — скиллы общего каталога уже на месте; нужен для параллельных экземпляров (пример — `driver_m31_fast.sh`).
2. **Добор чистых прогонов.** `topup_runs.py` с `HARNESS_TOPUP_R4=<каталог итоговой конфигурации>`: запросы без двух чистых прогонов получают недостающие.
3. **Пятый раунд границ** по провалам первого выбора: правки описаний, `check_skills.py`, `build_docs.py`, перепрогон изменённых наборов.
4. **Сценарии.** `python3 -B tests/run_scenarios.py --tree current --model minimax/MiniMax-M3.1-Flash --only <id> --exact [--runs 3] --jobs 1 [--resume] --out <каталог>`; `--resume` не перезапускает прогоны с готовой трассой.
5. **Сводки.** `w7_01_root_report.py` (`HARNESS_TOPUP_BASE`, `HARNESS_TOPUP_R4`, `HARNESS_REGISTRY_NOTE`), `merge_reports.py`, `python3 tests/run_coverage.py --scenarios-report /tmp/opencode/runs/w7-02-merged/report.json --out docs/processes/w7-02-coverage.json --update`, `tick_ids.py`.
6. **Отчёты.** Обновить `w7-01-triggers.md`, `w7-02-regression.md`, `w7-06-inventory.md`, `w7-07-report.md`; при прохождении приёмки — тег и проверка установки по тегу.

## Заметки

- `child_failures.py <каталог> <HH:MM>` — guard: сессии `zai`, отдельные сессии и отказы дочерних агентов по квоте `zai` в каталоге прогона.
- `quota_check.py` — признак ограничения провайдера в файлах шага; шаг ждёт 10 минут и повторяется.
- `salvage_c01_run2.py` — сборка трассы прогона, остановленного из-за дефекта чтения сообщений (разовый случай).
- Исходные результаты: `../w7-01-runs/` и `../w7-02-scenarios-minimax/` (при очистке `/tmp` восстановить их в `/tmp/opencode/runs/`).
