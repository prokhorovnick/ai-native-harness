# W6.05 — обязательные статусы MR, merge commit и запрет публикации

Репозиторий `zephyr/zephyr` (Gitea 28.5.0), ветка `main`.

## Настройки

- **Защита ветки `main`**: push запрещён всем (`enable_push: false`), force push и удаление запрещены, обязательные контексты статусов — `ci-check / guard (pull_request)`, `ci-check / linux (pull_request)`, `ci-check / windows (pull_request)`, `ci-check / macos (pull_request)`, `ci-check / android (pull_request)`, `ci-check / ios (pull_request)`; `block_on_outdated_branch`, `block_on_rejected_reviews`, `block_on_conflicting_reviews`.
- **Защита тегов `v*`**: создавать и удалять может только `zephyr-admin` (белый список).

## Проверки

| Что проверялось | Результат |
|---|---|
| Merge MR #18 при незавершённых статусах (22:03Z) | HTTP 405, «Not all required status checks successful» |
| Прямой push в `main` (ветка с лишним коммитом) | отклонён: `pre-receive hook declined` |
| Создание тега `v9.9.9` от `zephyr-agent` после включения защиты | HTTP 422, «user not allowed to create protected tag» |
| MR #18, прогон 25 | шесть статусов success; guard: 7 коммитов Conventional Commits, `format`, `lint`, `test` |
| Merge MR #18 | merge-коммит `75c9fa7d70`, родители `8ae6eea8` и `0fdbc7f6` |
| Отрицательный MR #19 (коммит «правка без префикса») | guard: «коммит f1ee341a не Conventional Commit»; merge: HTTP 405; MR закрыт, ветка удалена |
| Публикация при упавшей платформе | прогон 22: android — failure, задание `publish` не выполнялось (отменено вместе с прогоном) |

Публикация релиза выполняется заданием `publish` с `needs: [guard, build-linux, build-windows, build-macos, build-android, build-ios]`: без успеха guard и каждой обязательной платформы задание не запускается.

## Замечание

До включения защиты тегов тестовый тег `v9.9.9` был создан через API и удалён через минуту; релиз не выпускался. Создание тега через API запускает workflow `ci-release` (прогон 22) — тестовые теги `v*` в репозитории не создаются.

## Доказательства

- `docs/processes/w6/run-25/` — статусы, журналы и снимки зелёного прогона MR #18;
- `docs/processes/w6/run-26/` — журналы отрицательного прогона (guard failure);
- `docs/processes/w6/run-22/` — журналы релизного прогона с упавшей платформой (publish не выполнялся).
