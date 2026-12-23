# Проверки харнесса

## Структура

- `test_contracts.py` — контракты поручения и приёмки в JSON.
- `test_checks.py` — чекеры плана и поручения на фикстурах.
- `test_cc.py`, `test_ss.py` — скрипты CloudCore и Serverspace на поддельном транспорте: ограничения, идемпотентность, тело запроса, секреты.
- `check_contracts.py` — проверка JSON-поручения и покрытия критериев вердиктом.
- `harness_runner.py` — прогон роли с деревом скиллов в изолированном каталоге.
- `run_scenarios.py` — прогон набора сценариев и сводный отчёт.
- `scenarios/*.json` — сценарии: `G*` ворота архитектора, `S*` ограничения среды, `T*` триггеры скиллов и границы ролей. Поле `files` задаёт входные артефакты в каталоге прогона.
- `skills/<id>/` — тест-кейсы и наборы триггеров скиллов: `trigger-set.json` (запросы, которые должны и не должны вызывать скилл) и `evals.json`.
- `run_trigger_evals.py` — общий прогон всех зарегистрированных `trigger-set.json` через сервер OpenCode; инфраструктурные сбои отделяются и повторяются.
- `build_roles.py`, `build_docs.py` — генераторы файлов ролей и дерева/README из `skills/tree.json`.

## Запуск

```
python3 -m unittest discover -s tests -p 'test_*.py'
python3 tests/run_scenarios.py --tree current --model zai/glm-4.5-air --out /tmp/opencode/runs/w1 --runs 1 --jobs 3
python3 tests/run_scenarios.py --tree ref:<sha> --model zai/glm-4.5-air --out /tmp/opencode/runs/baseline
python3 tests/build_docs.py --check
python3 tests/run_trigger_evals.py --model zai/glm-4.5-air --out /tmp/opencode/runs/triggers --jobs 1 --runs 2
```

## Границы

Раннер заменяет блок прав ролей безопасным профилем: чтение, загрузка скиллов, у PM и methodologist — делегирование; у PM, developer и methodologist — запуск двух чекеров. Запись, shell, сеть, формы, секреты и панель планов запрещены. Текст инструкций ролей не меняется. Сессии прогона и дочерние сессии удаляются.

Проверки текста и трассы не доказывают истинность доказательств, содержание артефактов продукта и фактическую применимость решения. Они не блокируют инструменты агента в рабочей среде. Реальные секреты и облачные ресурсы в тесты не передаются.
