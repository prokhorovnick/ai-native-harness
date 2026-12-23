# Привязка процессов к ядру скиллов

Статус: ядро переведено на новые инструкции (W1). Содержание `design-*`, `developer-*`, `infra-*` переписывается в W2–W3; их каталоги уже перенесены и переименованы.

| Процесс/процедура | Канонический скилл | Владелец |
|---|---|---|
| Маршрутизация, переходы, блокеры | office-process | PM |
| P01, координация P02–P06, P08 | pm-process | PM |
| Итоговый отчёт | pm-report | PM |
| S01 | office-plans | PM |
| S02 | office-secrets | Исполнитель операции |
| S03 | office-knowledge | Автор результата |
| Проектирование P02/P03 | design-* | Designer |
| Исполнение P02/P03 | developer-*, infra-* | Developer |
| P05 | methodologist-harness-guard, methodologist-skill-creator | Methodologist |
| Испытания харнесса | methodologist-process-tests | Methodologist |
| P06 | Роль meta | Meta |

## Что сделано в W1

- Восемь скиллов PM сведены в `pm-process`; добавлен `pm-report`.
- Общие правила вынесены в `office-process`, `office-plans`, `office-knowledge`, `office-secrets`.
- Шесть ролей переписаны в короткие карточки; добавлена матрица скиллов и офисных инструментов, запрещены `execute` и управление сессиями у ролей, которым они не нужны.
- Каталоги перенесены по доменам; `manage-*` переименованы в `office-*` и `infra-*`. Прежние инструкции лежат в `docs/retired/` до завершения сверки фактов.
- `check_harness.py` проверяет матрицу скиллов и инструментов; `check_skills.py` — дерево, бюджеты, ссылки, канонические места правил и дословные повторы.
- Внутренние имена скриптов стендов (`manage-linux`, `manage-macos`, `manage-windows` в путях, службах и конфигах) не переименовывались: они соответствуют уже развёрнутым стендам.

## Что дальше

1. W2: `design-*` (включая пустой `design-component-specs` и новый `design-research`), `developer-*` (новые `developer-implement`, `developer-deploy`).
2. W3: `infra-*` — ранбуки с контрактом шага, скрипты, общий `infra-stand`.
3. W4: удалить `docs/retired/` после сверки фактов, сгенерировать README и дерево, итоговый прогон.
