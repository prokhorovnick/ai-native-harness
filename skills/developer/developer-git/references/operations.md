# Операции developer-git

Все операции возвращают конверт `harness-cli/1`: `taskId`, `operation`, `status`, `duration`, `retryability`, `dryRun`, `checks`, `evidence`, `artifacts`, `changes`, `blockers`, `commands`, `limits`. Коды возврата: 0 — `ok` или `dry-run`, 1 — `failed`, 2 — `blocked`, 3 — `timeout`, 64 — ошибка использования, 70 — внутренняя ошибка.

Общие аргументы: `--root` (корень проекта), `--task` (файл поручения: `id` и `scope`), `--task-id`, `--timeout`, `--scope` (граница, можно повторять), `--base`, `--remote`; для мутирующих — `--apply`.

## status

Состояние без изменений: remote и его адрес, текущая ветка, базовая ветка, upstream и отставание, staged/unstaged/untracked, конфликты, границы задачи. Проверки: `remote`, `branch`, `base`, `upstream`, `conflicts`, `scope`. Блокеры: `not-a-repository`, `root-mismatch`, `git-status-failed`, `bad-remote-or-base`.

## sync

Получает remote (`git fetch --prune`) и сравнивает HEAD с upstream или базовой веткой; проверяет слияние без изменения рабочего дерева (`git merge-tree`). Без `--apply` — план. С `--apply`: только `git merge --ff-only`, если рабочее дерево чистое и ветка позади. Блокеры: `fetch-failed`, `secret-unavailable`, `base-missing`, `compare-failed`, `diverged`, `dirty-worktree`, `ff-failed`.

## start

Создаёт ветку задачи от актуальной базовой ветки (`<remote>/<base>` после получения). Имя — `--branch` или `task/<id поручения>`. Блокеры: `bad-branch-name`, `branch-is-base`, `branch-exists`, `dirty-worktree`, `base-missing`, `fetch-failed`.

## check

Проверка перед сдачей: работа не в базовой ветке, нет конфликтов, нет чужих коммитов (автор не совпадает с идентификатором автора из `git var GIT_AUTHOR_IDENT`), все изменения в границах задачи, в изменениях нет секретов. Блокеры: `base-missing`, `secret-in-diff`, `diff-unreadable`.

## commit

Аргументы: `--message` или `--message-file`, `--file` (можно повторять). Файлы к коммиту — изменения в границах задачи или явный список; чужие staged-изменения в коммит не входят (`git commit --only -- <пути>`). Перед коммитом: ветка задачи, конфликты, чужие коммиты, секреты в выбранных файлах. После коммита сверяется состав коммита с выбранными файлами. Изменений нет — `nothing-to-commit`. Блокеры: `scope-missing`, `bad-path`, `out-of-scope`, `message-missing`, `message-unreadable`, `bad-commit-message`, `precheck-failed`, `secret-in-diff`, `add-failed`, `commit-failed`, `commit-mismatch`.

## push

Отправляет ветку задачи (`git push --set-upstream <remote> HEAD:refs/heads/<ветка>`) без силовых флагов. Перед отправкой получает remote и сверяет SHA: ветка на сервере позади или равна HEAD — можно отправлять; на сервере есть коммиты, которых нет локально, — блокер `remote-ahead`. Повторный вызов при совпадении SHA — `up-to-date`. Блокеры: `on-base-branch`, `fetch-failed`, `secret-unavailable`, `remote-ahead`, `push-failed`.

## mr

MR для ветки задачи в Gitea: открытый MR для ветки используется повторно (`mr-exists`), иначе создаётся новый. Заголовок — `--title` или тема последнего коммита; описание — `--body`, `--body-file` или поручение и список коммитов. Блокеры: `on-base-branch`, `provider-unsupported`, `remote-unparsed`, `secret-unavailable`, `api-failed`, `api-rejected`, `api-unexpected`, `title-missing`, `body-unreadable`.

## submit

Сдача задачи: коммит изменений (если есть), отправка ветки (если нужно), MR (создать или использовать открытый). Каждый шаг идемпотентен, поэтому после обрыва `submit` можно повторить: выполненные шаги пропускаются.

## merge

Отдельная защищённая операция. Аргументы: `--mr <номер>`, `--confirm <номер>`, `--verdict <файл вердикта PM>`. Условия: подтверждение номера, вердикт PM принят (`taskId` совпадает, `status: accepted`, все критерии `passed`), MR открыт и сливается без конфликтов, голова MR совпадает с локальным HEAD, проверки коммита в состоянии `success`. Слияние — merge commit. Повторный вызов после слияния — `merged`. Блокеры: `mr-required`, `confirm-mismatch`, `verdict-required`, `verdict-unreadable`, `verdict-not-accepted`, `mr-not-open`, `head-mismatch`, `not-mergeable`, `checks-not-green`, `merge-unconfirmed`.

## Секреты и журнал

Если профиль проекта указывает секрет репозитория (`repositories[].secret` → `secrets[].name`, хранилище `office` или `project`), команды к remote и запросы к API выполняются через механизм `office-secrets`: значение ключа только в окружении команды. Полный вывод — в `.harness/state/<taskId>/<operation>/`, в конверте — ограниченный хвост.

## hosting_admin

Операции `hosting_admin.py` управляют хостингом продукта в Gitea: `org`, `repo`, `clone`, `status`.

| Операция | Действие | Идемпотентность |
|---|---|---|
| `org` | Создать приватную организацию продукта: `POST /orgs` | Повторный вызов при существующей организации — `organization` без изменения |
| `repo` | Создать приватный репозиторий в организации: `POST /orgs/<org>/repos` с `auto_init` | Повторный вызов — `repository`; публичный репозиторий — блокер `repository-public` |
| `clone` | Клонировать репозиторий в рабочую директорию проекта | Непустой каталог — `clone` без изменения |
| `status` | Показать организации пользователя и её репозитории | Только чтение |

Общие аргументы: `--organization`, `--name`, `--path`, `--remote`; для мутирующих — `--apply`. Организация
и репозиторий берутся из `hosting.organization` профиля, если не переданы явно. Блокеры: `provider-unsupported`,
`remote-unreadable`, `remote-unparsed`, `bad-organization`, `bad-repository-name`, `bad-target`,
`secret-unavailable`, `api-failed`, `api-rejected`, `repository-public`, `clone-failed`.

Создание организации требует прав администратора Gitea: отказ 403 — блокер `api-rejected`, а не обход.
