# Харнесс (ai-native-harness)

Агенты и скиллы офиса. Ядро ([ai-native-deploy](https://github.com/prokhorovnick/ai-native-deploy)) ставит на сервер
офиса только OpenCode и OpenChamber — харнесс приходит сюда и ставится в проект.

## Состав

```
agents/<роль>.md      — режимы (агенты OpenCode)
skills/<скилл>/       — скиллы (SKILL.md и references/)
```

Сейчас в харнессе шесть режимов: `pm` (вход заказчика), `designer`, `developer`, `methodologist`, `meta`,
`monitoring`.

## Нейминг скиллов

Приставка в имени — роль, которой скилл принадлежит.

- `pm-*` — скиллы PM: `pm-conversation`, `pm-clarification`, `pm-use-cases`,
  `pm-create-backlog`, `pm-task-planning`, `pm-troubleshooting`, `pm-delegate` (делегирование
  и критерии приёмки), `pm-report`.
- `designer-*` — работа проектировщика с заказчиком: `designer-clarification-loop`,
  `designer-requirement-development`.
- `design-*` — проектирование артефактов: `design-ui`, `design-solution-arch`,
  `design-component-specs`, `design-enterprise`.
- `developer-*` — работа разработчика: `developer-reverse-engineering` — полное
  описание существующего приложения без исходников и клон по нему; `developer-ci` — непрерывная сборка
  клиентских приложений в Gitea Actions на собственных раннерах стендов.
- `manage-*` — работа с внешними системами и знанием проекта: `manage-openchamber` — модели агентов, файловые инструменты, анкеты и секреты в OpenChamber; `manage-cloudcore`, `manage-serverspace` — управление хостингом Serverspace через Public API v1 (жизненный цикл серверов любой учётки: цена/создание/питание/изменение/удаление/диагностика), `manage-timeweb-domains`, `manage-llm-proxy` — эксплуатация LLM-прокси заказчика на Serverspace («стабильный primary + одноразовый фронт»: primary с cli-proxy-api, фронт с nginx, переезд фронта, вставка токенов провайдеров), `manage-windows`, `manage-macos`, `manage-linux`, `manage-ios` — среда сборки и живой запуск iOS на macOS-стенде (Xcode 16.4 на Intel, симулятор, `.app`, `simctl`), `manage-android` — среда сборки Android и живой запуск в redroid на Linux-стенде (JDK/SDK/NDK, `cargo-apk2`, binder, `adb`); `manage-knowledge` — сбор и ведение знаний проекта в `knowledge.md` (решения, профили доступов без значений секретов, команды, грабли); `manage-plans` — to-do лист в панели OpenChamber: план под задачу (`kind: plan`), передача плана в дочернюю задачу и связь с её сессией, отметка выполненных шагов исполнителем, остаток — to-do (`kind: todo`); `manage-workflows` — библиотека бизнес-процессов: описание каждого процесса отдельным файлом в `references/`, по шаблону скилла.
- `methodologist-*` — отладка харнесса: `methodologist-skill-creator` — создание, проверка, бенчмарк и
  оценка скиллов; `methodologist-harness-guard` — правило состава ролей, запрет создания агентов, разделение
  проектирования и реализации, проверка прав (`scripts/check_harness.py`).

## Как попадает в проект

OpenCode читает из каталога проекта:

```
<проект>/.opencode/agents/<роль>.md     — режимы
<проект>/.opencode/skills/**            — скиллы
<проект>/.opencode/commands/*.md        — команды (/office_hire и другие)
```

Харнесс ставится командой `office-hire` (в OpenChamber — `/office_hire`): она клонирует репозиторий по тегу или ветке `main`
и раскладывает `agents/` и `skills/` в `.opencode/` проекта, записывая состав файлов в `.opencode/harness.lock`. Чужие файлы
проекта команда не трогает. Версия харнесса — тег репозитория вида `vГГГГ-ММ-ДД` или `vГГГГ-ММ-ДД-<суффикс>`.

## Правила

- В файлах агента — вся инструкция режима: что делает, чего не делает, какие права и скиллы.
- Модели в ролях не закрепляются: строки `model:` в frontmatter нет — модель назначает заказчик в интерфейсе
  OpenChamber.
- Права агента — блок `permissions:` в его файле. Правила сопоставляются по шаблону пути, последнее совпадение выигрывает:
  разрешения ставь после общего `deny`, точечные запреты — в конец.
- Инструкции пишутся вместе с заказчиком в режиме `methodologist` и сразу попадают сюда коммитом.
- План работ и to-do — в панели OpenChamber (Project knowledge): план (`kind: plan`) — шаги текущей задачи, to-do (`kind: todo`) — остаток после неё; скилл `manage-plans`. Знание проекта — в `knowledge.md` (скилл `manage-knowledge`). План в файле `~/.opencode/plan` — другой артефакт, панель его не показывает.
- Скиллы и роли пишет методолог; PM и исполнители заказывают их через Agent Task, а не правят сами.
- Серверы, стенды во внешних системах (CloudCore, `*-vm-windows`, `*-vm-linux`), MCP-мосты и эксплуатационные доступы —
  `developer` (спецификация инфраструктуры — `designer`, развёртывание — `developer`); конфиг OpenCode и сервер
  офиса — `meta`; роли и скиллы — `methodologist`.
- **Состав ролей утверждён заказчиком и фиксирован:** `pm`, `designer`, `developer`, `methodologist`, `meta`,
  `monitoring`. Агент не создаёт новых агентов и файлы `agents/*.md` вне состава, не заводит сессий/Agent Task с
  агентом вне состава; новая роль — только решение заказчика вне агентской сессии. Права: у methodologist `edit`
  на `agents/` открыт точечно только на шесть утверждённых файлов; у остальных `edit` на `agents/**` и `skills/**`
  закрыт; `subagent` разрешён только по именам ролей из состава (`pm` → `designer`, `developer`, `methodologist`,
  `meta`, `monitoring`; `methodologist` → `pm`, `designer`, `developer`, `meta`, `monitoring`; остальные — без
  субагентов). Проверка: `python3 skills/methodologist-harness-guard/scripts/check_harness.py`.
- **Для продукта и его инфраструктуры поиск решения и проектирование — один агент, реализация — другой (не тот же):**
  проектирует `designer`, реализует `developer`. PM не отдаёт эти этапы одному исполнителю и не выполняет их сам.
  Обновление инструкций харнесса PM передаёт напрямую `methodologist`. Закреплённый `model:` в ролях не используется;
  `check_harness.py` показывает по нему предупреждение, а не ошибку.

## История

Правки харнесса — коммитом в `main`, с тегом для фиксации версии в проекте.
