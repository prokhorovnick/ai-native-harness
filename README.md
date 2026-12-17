# Харнесс (ai-native-harness)

Агенты и скиллы офиса. Ядро ([ai-native-deploy](https://github.com/prokhorovnick/ai-native-deploy)) ставит на сервер
офиса только OpenCode и OpenChamber — харнесс приходит сюда и ставится в проект.

## Состав

```
agents/<роль>.md      — режимы (агенты OpenCode)
skills/<скилл>/       — скиллы (SKILL.md и references/)
```

Сейчас в харнессе пять режимов: `pm` (вход заказчика), `designer`, `developer`, `methodologist`, `meta`.

## Нейминг скиллов

Приставка в имени — роль, которой скилл принадлежит.

- `pm-*` — скиллы PM: `pm-conversation`, `pm-openchamber`, `pm-clarification`, `pm-use-cases`, `pm-dod`,
  `pm-create-backlog`, `pm-task-planning`, `pm-troubleshooting`, `pm-delegate`, `pm-report`.
- `designer-*` — работа проектировщика с заказчиком: `designer-clarification-loop`,
  `designer-requirement-development`.
- `design-*` — проектирование артефактов: `design-ui`, `design-solution-arch`,
  `design-component-specs`, `design-enterprise`.
- `developer-*` — работа разработчика: `developer-reverse-engineering` — полное
  описание существующего приложения без исходников и клон по нему.
- `manage-*` — работа с внешними системами: `manage-cloudcore`, `manage-timeweb-domains`.
- `methodologist-*` — отладка харнесса: `methodologist-skill-creator` — создание, проверка, бенчмарк и
  оценка скиллов.

## Как попадает в проект

OpenCode читает из каталога проекта:

```
<проект>/.opencode/agents/<роль>.md     — режимы
<проект>/.opencode/skills/**            — скиллы
<проект>/.opencode/commands/*.md        — команды (/office_hire и другие)
```

Харнесс ставится командой `office-hire` (в OpenChamber — `/office_hire`): она клонирует репозиторий по тегу или ветке `main`
и раскладывает `agents/` и `skills/` в `.opencode/` проекта, записывая состав файлов в `.opencode/harness.lock`. Чужие файлы
проекта команда не трогает. Версия харнесса — тег репозитория вида `vГГГГ-ММ-ДД`.

## Правила

- В файлах агента — вся инструкция режима: что делает, чего не делает, какие права и скиллы.
- Модели назначает заказчик в интерфейсе OpenChamber, а не в файлах: строку `model:` в frontmatter меняйте только
  осознанно.
- Права агента — блок `permissions:` в его файле. Правила сопоставляются по шаблону пути, последнее совпадение выигрывает:
  разрешения ставь после общего `deny`, точечные запреты — в конец.
- Инструкции пишутся вместе с заказчиком в режиме `methodologist` и сразу попадают сюда коммитом.

## История

Правки харнесса — коммитом в `main`, с тегом для фиксации версии в проекте.
