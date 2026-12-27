# SDD v1 — аудит исходного состояния (W0)

Дата: 2026-12-26. Исполнитель: developer. Источники: репозиторий `ai-native-harness` (ветка `main`,
HEAD `1833eeb`) и `ai-native-deploy` (HEAD `5edec73`).

## 1. Исходное состояние репозиториев

| Репозиторий | Ветка | HEAD | Незакоммиченные изменения |
|---|---|---|---|
| `ai-native-harness` | `main` | `1833eeb` | есть — чужое переносное рабочее состояние REA (см. п. 2) |
| `ai-native-deploy` | `main` | `5edec73` | нет |

Чужие изменения в харнессе: перенос `skills/developer/developer-reverse-engineering/` в домен
`skills/reverse/` (`reverse-process`, `reverse-registries`, `reverse-lab`, `reverse-acceptance`),
новый агент `agents/reverse-engineer.md`, правки `skills/tree.json`, `tests/coverage.json`,
`tests/harness_runner.py`, `tests/office_hire_check.py`, `tests/test_roles.py`, `tests/test_secrets.py`,
`skills/office/office-process/SKILL.md`, `skills/office/office-process/scripts/contract.py`,
`skills/methodologist/methodologist-harness-guard/scripts/check_harness.py`,
`skills/office/office-secrets/scripts/office-key.mjs`, `README.md`, `skills/TREE.md`, `.gitignore`,
`docs/migration/README.md`, `agents/developer.md`, `agents/pm.md`, `agents/methodologist.md`.

Это работа по другой инициативе (обратная разработка). SDD v1 её не трогает и не коммитит: файлы
REA лежат в рабочем дереве как есть. Все правки SDD выполняются точечно и проверяются на сосуществование.

## 2. Проверки исходного состояния

| Проверка | Команда | Результат |
|---|---|---|
| Полный набор unit-тестов | `python3 -m unittest discover -s tests -p 'test_*.py'` | `Ran 305 tests` — `OK` |
| Состав ролей и права | `check_harness.py --root .` | проверяется в W8 |
| Дерево скиллов | `check_skills.py --root .` | проверяется в W8 |
| Свежесть сгенерированного дерева и README | `python3 tests/build_docs.py --check` | проверяется в W8 |

Базовая линия зафиксирована: 305 тестов, все проходят. Регрессия SDD v1 считается по этой точке.

## 3. Карта файлов, которые меняет SDD v1

### 3.1. Новые файлы

| Файл | Назначение | Волна |
|---|---|---|
| `skills/office/office-sdd/SKILL.md` | общий скилл SDD: контракт заказа, переходы, владение артефактами | W1 |
| `skills/office/office-sdd/references/*.md` | разбор контракта: структура репозитория, жизненный цикл, трассировка, правила, восстановление | W1 |
| `skills/office/office-sdd/templates/feature/*.md` | шаблоны `intent`, `proposal`, `specs`, `tasks`, `report` | W1 |
| `skills/office/office-sdd/templates/small/*.md` | сокращённый комплект `small` | W1 |
| `skills/office/office-sdd/templates/product/*` | `product.yaml`, `README.md` продукта | W1 |
| `skills/office/office-sdd/templates/adr.md` | шаблон архитектурного решения | W1 |
| `skills/office/office-sdd/templates/reverse/as-is.md` | форма описания AS IS | W1 |
| `skills/office/office-sdd/scripts/sdd.py` | CLI: `product`, `order`, `artifact` | W2 |
| `skills/office/office-sdd/references/product.schema.json` | схема `product.yaml` | W2 |
| `tests/test_sdd.py` | проверки CLI, валидаторов, переходов | W2, W8 |
| `tests/fixtures/sdd/*` | фикстуры | W2 |
| `docs/processes/sdd-v1/*` | журнал, отчёт, карта | W0–W9 |

### 3.2. Изменяемые файлы

| Файл | Что меняется | Волна |
|---|---|---|
| `skills/tree.json` | новый скилл `office-sdd` в домене `office` | W1 |
| `skills/TREE.md`, `README.md` | регенерация генератором (`tests/build_docs.py`) | W1, W8 |
| `skills/office/office-process/SKILL.md` | переходы SDD в маршрутном скилле | W4 |
| `skills/office/office-process/references/templates.md` | форма заказа в контракте поручения | W4 |
| `skills/office/office-plans/SKILL.md` | связь оперативного плана и `tasks.md` | W4 |
| `skills/office/office-knowledge/SKILL.md` | ссылка на продуктовые знания вместо дубля | W4 |
| `skills/office/office-project/references/project.schema.json` | поля продукта и хостинга | W3 |
| `skills/office/office-project/scripts/project.py` | обнаружение и проверка продуктового репозитория | W3 |
| `skills/office/office-secrets/SKILL.md` | доступ к хостингу для операций SDD | W3 |
| `skills/pm/pm-process/SKILL.md` | регистрация заказа, `intent`, `proposal` | W4 |
| `skills/pm/pm-report/SKILL.md` | отчёт по заказу, вердикты по AC | W6 |
| `skills/design/design-research/SKILL.md` | исследования в контексте заказа | W5 |
| `skills/design/design-solution-arch/SKILL.md` | часть `specs.md`, ADR | W5 |
| `skills/design/design-component-specs/SKILL.md` | спецификации компонентов и контракты | W5 |
| `skills/design/design-enterprise/SKILL.md` | инфраструктурная часть `specs.md` | W5 |
| `skills/design/design-ui/SKILL.md` | UI/UX-спецификация и прототип | W5 |
| `skills/developer/developer-implement/SKILL.md` | реализация по `tasks.md`, трассировка | W6 |
| `skills/developer/developer-git/SKILL.md` | ветка заказа, публикация этапов, продуктовый MR | W3, W6 |
| `skills/developer/developer-git/scripts/hosting.py` | создание организации, репозитория, ветки | W3 |
| `skills/developer/developer-git/scripts/git.py` | операции ветки заказа | W3 |
| `skills/developer/developer-test/SKILL.md` | проверка критериев приёмки | W6 |
| `skills/developer/developer-reverse-engineering` → `skills/reverse/*` | единый каталог `reverse/<id>/` | W7 |
| `skills/reverse/reverse-process/SKILL.md` и ссылки | привязка к продуктовому заказу | W7 |
| `skills/reverse/reverse-acceptance/SKILL.md` | приёмка AS IS/TO BE | W7 |
| `tests/scenarios/*` | сценарии SDD | W8 |
| `tests/coverage.json` | регистрация новых проверок | W8 |
| `tests/README.md` | описание новых проверок | W8 |

### 3.3. Что SDD v1 не меняет

- `ai-native-deploy`: ядро ставит OpenCode и OpenChamber; новых операций SDD не требует. Изменения
  deploy возможны только если аудит W8 покажет нехватку (например, проверка нескольких клонов).
- `agents/*.md`: роли утверждены заказчиком и фиксированы; SDD v1 новых ролей не вводит.
  Правила инструментов перегенерируются `tests/build_roles.py` из `skills/tree.json` — механизм уже есть.
- Ядро OpenCode и OpenChamber.

## 4. Механизмы, которые SDD v1 переиспользует

| Механизм | Где | Как используется |
|---|---|---|
| `automation/contract.py` | `automation/` | конверт результата операций `sdd.py` |
| `office-process/scripts/contract.py` | `skills/office/office-process/` | контракт поручения; расширяется полем заказа |
| `office-plans` | `skills/office/office-plans/` | оперативный план; `tasks.md` — задачи реализации |
| `office-knowledge` | `skills/office/office-knowledge/` | рабочие знания; продуктовые — в репозитории |
| `office-secrets` + `office-key.mjs` | `skills/office/office-secrets/` | доступ к токену Gitea без чтения значения агентом |
| `developer-git` (`git.py`, `hosting.py`) | `skills/developer/developer-git/` | ветка заказа, push, MR, создание репозиториев |
| `office-project` (`project.py`) | `skills/office/office-project/` | профиль, обнаружение, `doctor` |
| `check_skills.py`, `check_harness.py` | `skills/methodologist/methodologist-harness-guard/` | инварианты дерева и ролей после правок |
| `tests/build_roles.py`, `tests/build_docs.py` | `tests/` | регенерация прав ролей и дерева |
| `tests/run_scenarios.py` | `tests/` | сквозные сценарии |

## 5. Границы полномочий

- Агент не читает значения секретов: токен Gitea передаётся в окружение команды механизмом `office-key`.
  Проверено: `office-key --key ZEPHYR_GITEA_ADMIN_TOKEN` в текущем каталоге возвращает код 3
  (ключа нет) — глобального токена Gitea в хранилище офиса нет; проектные ключи Gitea привязаны
  к каталогу `/data/projects/zephyr` и доступны только из него.
- Права ролей не расширяются: `office-sdd` добавляется в домен `office`, доступный всем семи ролям
  через `skills/tree.json`; `build_roles.py` перегенерирует правила.
- Приватность: организация и репозиторий продукта создаются приватными; переход на публичный
  доступ запрещён.
- Существующие ресурсы не удаляются и не перезаписываются: операции создания идемпотентны.

## 6. Внешние обстоятельства

| Обстоятельство | Факт | Влияние |
|---|---|---|
| Gitea доступен | `https://gitea.zephyr.prokhorovnick.ru` отвечает 200; API отвечает 403 без токена («Only signed in user is allowed to call APIs») | пилот возможен с токеном; без токена — блокер |
| Организация продукта | `zephyr` уже существует и приватна | пилотный продукт создаётся в своей организации |
| Проектные секреты | `ZEPHYR_GITEA_ADMIN_TOKEN`, `ZEPHYR_GIT_TOKEN` привязаны к `/data/projects/zephyr` | пилот ведётся в отдельном каталоге с собственным привязанным ключом либо в `zephyr` — решение в W9 |
| Токен агента Gitea | `zephyr-agent` — не администратор | создание организации требует прав администратора |
| Развёрнутое ядро | `ai-native-deploy` ставит OpenCode и OpenChamber, ставит харнесс в проект | установка SDD идёт через `office-hire`, изменения ядра не требуются |

## 7. Порядок волн по фактам

W0 → W1 (стандарт) → W2 (автоматизация) → W3 (Gitea и профиль) → W4 (PM) → W5 (проектирование) →
W6 (разработка и приёмка) → W7 (обратная разработка) → W8 (установка и регрессия) → W9 (пилот).

Порядок подтверждён: скилл `office-sdd` должен существовать до того, как роли начнут на него ссылаться;
CLI — до того, как появятся проверки; Gitea — до того, как заказ получит ветку и MR.

## 8. Вывод W0

Источник каждой правки известен, способ установки — `office-hire` (кладёт `agents/`, `skills/`, `automation/`),
проверки — `tests/` и guard-скрипты. Внешние блокеры: токен Gitea для пилота (W9); при его отсутствии
пилот выполняется локально и результат помечается частичным.
