# W8.02 — ядро автономного исполнения и единая приёмка

Дата: 2026-12-27. Продолжение `w8-01-autonomy.md`: устранение дефектов, обнаруженных при повторной проверке.

## 1. Что исправлено

| Дефект | Исправление |
|---|---|
| Пустой заказ считался завершённым | Состояние `initializing`, признак `planReady`, запрет завершения без обязательных пунктов |
| Отменённый заказ продолжал работу | Терминальные состояния проверяются до вычисления следующего действия |
| Ожидание решения заказчика терялось | Решения заказчика хранятся в состоянии и блокируют завершение |
| Зависимые задачи считались независимыми | Граф зависимостей, проверка циклов, `state ready` |
| Приёмка принимала `FAIL`, `UNVERIFIED` и прочерк вместо доказательства | Единый модуль приёмки `automation/execution_acceptance.py` |
| Противоречивые вердикты терялись | Конфликты вердиктов и дубликаты строк блокируют приёмку |
| Критерии в незаполненном документе исчезали | Такие критерии попадают в `undeclared` и блокируют приёмку |
| Снятие препятствия стирало историю попыток | Препятствие получает статус `resolved`, история сохраняется |
| Переименование гипотезы сбрасывало счётчик | Серии гипотез: переименование не сбрасывает, новая серия — только с основанием |
| Профиль проекта расширял полномочия | Профиль может только сужать; расширение — решением заказчика с областью, основанием и ссылкой |
| Состояние писалось без атомарности и версии | Атомарная запись, `revision`, `--expected-revision`, блокировка файла, журнал `events.jsonl`, контрольные точки |
| Два независимых механизма завершения | Единое решение `state can-finish` и переход `state transition --to accepted` |

## 2. Что добавлено

- `automation/execution_state.py` — модель состояния, проверка, атомарное сохранение, версия, блокировка, журнал.
- `automation/execution_graph.py` — зависимости, циклы, готовые и ожидающие пункты.
- `automation/execution_blockers.py` — реестр препятствий, политика, серии попыток.
- `automation/execution_limits.py` — лимиты и исчерпание.
- `automation/execution_decisions.py` — следующее действие, завершённость, переходы.
- `automation/execution_acceptance.py` — единая приёмка по критериям и доказательствам.
- `automation/execution_resume.py` — решение о возобновлении работы.
- `skills/office/office-autonomy/scripts/autonomy.py` — операции `policy show`, `blocker classify`,
  `state init|validate|show|update|next|ready|can-finish|transition|checkpoint|recover`, `resume check`.
- `skills/office/office-project/scripts/environment.py` — `inspect`, `plan`, `ensure`, `wait-ready`, `verify`, `recover`.
- `sdd.py`: операции `order blockers`, единая приёмка через общий модуль.
- Сценарии `tests/scenarios/AT01…AT30`; реестр покрытия расширен до 128 ID.

## 3. Проверки

| Проверка | Результат |
|---|---|
| `python3 -m unittest discover -s tests -p 'test_*.py'` | см. итоговый прогон |
| `check_harness.py`, `check_skills.py`, `check_references.py`, `check_version_policy.py`, `check_script_contracts.py`, `check_cli_supply.py`, `check_portability.py` | OK |
| `tests/build_docs.py --check`, `tests/build_roles.py --check` | OK |
| `tests/test_coverage.py` | 128 ID, битые ссылки на тесты обнаруживаются |

## 4. Что не сделано

- Поведенческие сценарии `AT01…AT30` не прогонялись: нужен сервер OpenCode и модель.
- Контроллер возобновления на уровне среды исполнения не реализован: `resume check` даёт решение,
  но не будит PM. Требуется исследование ядра и событий OpenCode/OpenChamber.
- Учёт времени и стоимости заказа в инструменте не ведётся: есть серии попыток и лимиты поручения.
- Интеграционные и длительные испытания (L3, L4) не проводились.

## 5. Как проверить

```
python3 -m unittest discover -s tests -p 'test_*.py'
python3 skills/methodologist/methodologist-harness-guard/scripts/check_skills.py --root .
python3 tests/run_scenarios.py --tree current --model <модель> --only AT04-stand-offline,AT13-context-loss,AT21-unverified-criterion,AT25-cancel-running-order --exact --jobs 1 --out /tmp/opencode/runs/autonomy
python3 tests/run_coverage.py --scenarios-report /tmp/opencode/runs/autonomy/report.json --out docs/processes/w8-02-coverage.json --update
```
