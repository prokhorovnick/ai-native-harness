# Возобновление W7.01 и W7.02 после сброса лимита провайдера

Состояние на 2026-12-26T12:15Z: `../w7-01-triggers.md`, `../w7-02-regression.md`, `../w7-07-report.md`.

Скрипты рассчитаны на рабочие каталоги `/tmp/opencode/w7` и `/tmp/opencode/runs`. Если они очищены, восстановить:

```bash
mkdir -p /tmp/opencode/w7 /tmp/opencode/runs/w7-triggers-final-changed/sets /tmp/opencode/runs/w7-triggers-final-pre-edit/sets
cp docs/processes/w7-01-resume/* /tmp/opencode/w7/
cp docs/processes/w7-01-runs/final-changed/sets/*.json /tmp/opencode/runs/w7-triggers-final-changed/sets/
cp docs/processes/w7-01-runs/pre-edit/sets/*.json /tmp/opencode/runs/w7-triggers-final-pre-edit/sets/
```

## Порядок

1. **Проба.** Один короткий запрос к `zai/glm-5.3-flash` через `oc_client.run`. Ответ `provider.quota` означает, что лимит ещё не сброшен.
2. **Заполнить наборы третьего раунда.** `python3 -B /tmp/opencode/w7/topup_runs.py` — запросы без чистого прогона и запросы с одним чистым прогоном получают недостающие прогоны (каталог `w7-triggers-final-changed`).
3. **Запустить цепочку.**
   - `bash /tmp/opencode/w7/driver_takeover.sh` — неизменённые наборы → ожидание четвёртого раунда → ожидание явного применения → C01 → сценарии PM → S01 ×2.
   - `bash /tmp/opencode/w7/driver_final.sh` — ожидание четвёртого раунда → его наборы → доведение прогонов → явное применение.
4. **Четвёртый раунд.** Когда драйвер напишет «ожидание четвёртого раунда границ»: `python3 -B /tmp/opencode/w7/apply_round4.py` (проверка бюджетов, `check_skills.py`, коммит, публикация, `r4-sets.txt`, маркер `round4-applied`). Наборы семи скиллов перепрогоняются по два раза.
5. **Сводки.** После `EXPLICIT_DONE` и `TAKEOVER_DONE`: `w7_01_final.py`, `make_w7_01_report.py`, `merge_reports.py`, `python3 tests/run_coverage.py --scenarios-report /tmp/opencode/runs/w7-02-merged/report.json --out docs/processes/w7-02-coverage.json --update`, `tick_ids.py`.
6. **Отчёты.** Обновить `w7-01-triggers.md`, `w7-02-regression.md`, `w7-06-inventory.md`, `w7-07-report.md`; при прохождении приёмки — тег и проверка установки по тегу.

## Заметки

- `driver_takeover.sh` на первой попытке не трогает готовые файлы наборов; повтор после квоты добавляет прогоны проваленным и не измеренным запросам.
- Шаг, упёршийся в квоту, ждёт 10 минут и повторяется (`quota_check.py`).
- `status_server.py` — локальный статус драйверов для проверки без модели (`http://127.0.0.1:8765/status`).
- `apply_round4.py` — предложение четвёртого раунда; копия лежит в `../w7-01-round4-proposed.py`.
