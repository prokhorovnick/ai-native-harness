# W8.01 — автономное ведение заказа

Дата: 2026-12-27. Область: роли `pm` и `developer`, скиллы `office-*`, `pm-*`, `developer-*`, `infra-stand`,
автоматизация `office-sdd` и новый скилл `office-autonomy`.

## 1. Что было не так

1. PM не был обязан продолжать работу после этапа: инструкции допускали «зафиксировать блокер либо частичный
   результат» без следующего действия, поэтому остановка на промежуточной фазе была формально корректной.
2. Понятие блокера объединяло устранимые препятствия (выключенный стенд, отсутствующая зависимость) и
   неустранимые без заказчика (бюджет, доступ). Устранимые препятствия не превращались в поручения.
3. Приёмка заказа в `office-sdd` определялась по наличию строк вердиктов: `FAIL` и `UNVERIFIED` тоже
   приводили к состоянию `accepted`. Это подтверждено отчётом `sdd-v1/report.md`: заказ пилота получил
   `accepted` при непроверенном критерии AC-005.
4. Подготовка среды не была связана с процессом: `infra-stand` умел поднимать стенд, но `ensure` запускал
   машину при неуспешном получении статуса, а `ready` проверял канал один раз без ожидания.
5. Лимиты описывались одним правилом на поручение; уровни (операция, препятствие, поручение, этап, заказ)
   не различались, поэтому длинная задача выглядела как исчерпание.
6. Испытания не проверяли автономность: сквозной сценарий содержал подсказку «вопросов не задавай» и
   исключал развёртывание.

## 2. Что сделано

### 2.1. Новый скилл `office-autonomy`

- `references/decision-policy.md` — зоны решения: `auto`, `office`, `customer`; политика проекта; форма вопроса.
- `references/blockers.md` — классы препятствий и реестр кодов с владельцами.
- `references/continuation.md` — цикл продолжения, состояние исполнения, восстановление после обрыва.
- `references/limits.md` — уровни лимитов и поведение при исчерпании.
- `scripts/autonomy.py` — операции `policy show`, `blocker classify`, `state init|show|update|next|can-finish`.

Скрипт считает решение по реестру и хранит состояние; работу исполнителей он не выполняет. Политика по
умолчанию разрешает обратимые действия внутри заказа и запрещает расходы, production и необратимые операции;
профиль проекта (`.harness/project.json`, раздел `autonomy`) может её уточнить.

### 2.2. Приёмка заказа по критериям

- `sdd.py`: добавлены `expected_criteria`, `parse_verdicts`, `acceptance`, `next_action`.
- `actual_state` выводит `accepted` только когда каждый объявленный критерий имеет `PASS` с доказательством.
- `order advance --status accepted` блокируется кодом `acceptance-incomplete`.
- Новые операции: `order remaining`, `order next`, `order can-accept`.
- `references/contract.md`: `blocked` больше не терминальное состояние; добавлен раздел «Приёмка по критериям».

### 2.3. Поведение ролей

- `agents/pm.md`, `pm-process`, `pm-report`: продолжение обязательно, переход между этапами не согласуется,
  препятствие — поручение на устранение, частичный результат — только когда доступные действия исчерпаны.
- `office-process`: состояние «принято → следующий этап», блокер останавливает только зависимые этапы.
- `office-plans`: план — согласованный маршрут; заблокированный шаг не останавливает независимые.
- `office-project`, `developer-test`, `developer-deploy`, `infra-stand`, `agents/developer.md`: подготовка среды —
  часть работы в границах заказа, а не повод остановиться.

### 2.4. Стенды

- `stand.py ensure`: не запускает стенд, если состояние не получено.
- `stand.py ready`: не запускает уже активный стенд, проверяет канал с повтором до `--wait` секунд.
- `stand.py ready` и `ensure` возвращают ошибку вместо запуска при недоступном статусе.

## 3. Проверки

| Проверка | Результат |
|---|---|
| `python3 -m unittest discover -s tests -p 'test_*.py'` | 435 тестов, OK |
| `check_harness.py`, `check_skills.py`, `check_references.py`, `check_version_policy.py`, `check_script_contracts.py`, `check_cli_supply.py`, `check_portability.py` | OK |
| `tests/build_docs.py --check`, `tests/build_roles.py --check` | OK |
| `tests/test_coverage.py` | 98 ID реестра, новые ID согласованы |

Новые тесты: `tests/test_autonomy.py` (28), расширены `tests/test_sdd.py` (приёмка по критериям) и
`tests/test_stand_cli.py` (готовность стенда). Новые сценарии поведения: `tests/scenarios/A01…A12`,
зарегистрированы в `tests/coverage.json` со статусом `planned`.

## 4. Что не сделано

- Поведенческие сценарии `A01…A12` и триггерный набор `office-autonomy` в этой среде не прогонялись:
  нужен сервер OpenCode и модель. Статус ID останется `planned` до прогона `tests/run_scenarios.py` и
  `tests/run_coverage.py --update`.
- Автоматическое возобновление после аварийного завершения сессии не реализовано: это уровень среды
  исполнения (OpenCode, OpenChamber, ядро `ai-native-deploy`), а не инструкций харнесса. Состояние
  исполнения и операции `state next` / `state can-finish` подготовлены как основа для такого контроллера.
- Уровни лимитов описаны и поддержаны счётчиком попыток по паре «пункт + код препятствия»; отдельный
  учёт бюджета времени заказа в инструменте не ведётся.

## 5. Как проверить

```
python3 -m unittest discover -s tests -p 'test_*.py'
python3 skills/methodologist/methodologist-harness-guard/scripts/check_skills.py --root .
python3 tests/run_scenarios.py --tree current --model <модель> --only A01-blocker-becomes-task,A02-stand-offline-no-question,A06-no-phase-confirmation,A08-unverified-criterion --exact --jobs 1 --out /tmp/opencode/runs/autonomy
python3 tests/run_coverage.py --scenarios-report /tmp/opencode/runs/autonomy/report.json --out docs/processes/w8-01-coverage.json --update
```
