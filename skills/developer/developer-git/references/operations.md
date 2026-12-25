# Операции developer-git

Все операции возвращают конверт `harness-cli/1`: `taskId`, `operation`, `status`, `duration`, `retryability`, `dryRun`, `checks`, `evidence`, `artifacts`, `changes`, `blockers`, `commands`, `limits`. Коды возврата: 0 — `ok` или `dry-run`, 1 — `failed`, 2 — `blocked`, 3 — `timeout`, 64 — ошибка использования, 70 — внутренняя ошибка.

Общие аргументы: `--root` (корень проекта), `--task` (файл поручения: `id` и `scope`), `--task-id`, `--timeout`, `--scope` (граница, можно повторять), `--base`, `--remote`, `--branch`; для мутирующих — `--apply`.

## status

Состояние без изменений: remote и его адрес, текущая ветка, базовая ветка, upstream и отставание, staged/unstaged/untracked, конфликты, границы задачи. Проверки: `remote`, `branch`, `base`, `upstream`, `conflicts`, `scope`. Блокеры: `not-a-repository`, `root-mismatch`, `git-status-failed`, `bad-remote-or-base`.

## sync

Получает remote (`git fetch --prune`) и сравнивает HEAD с upstream или базовой веткой; проверяет слияние без изменения рабочего дерева (`git merge-tree`). Без `--apply` — план. С `--apply`: только `git merge --ff-only`, если рабочее дерево чистое и ветка позади. Блокеры: `fetch-failed`, `secret-unavailable`, `base-missing`, `compare-failed`, `diverged`, `dirty-worktree`, `ff-failed`.

## start

Создаёт ветку задачи от актуальной базовой ветки (`<remote>/<base>` после получения). Имя — `--branch` или `task/<id поручения>`. Блокеры: `bad-branch-name`, `branch-is-base`, `branch-exists`, `dirty-worktree`, `base-missing`, `fetch-failed`.

## check

Проверка перед сдачей: работа не в базовой ветке, нет конфликтов, нет чужих коммитов (автор не совпадает с идентификатором автора из `git var GIT_AUTHOR_IDENT`), все изменения в границах задачи, в изменениях нет секретов. Блокеры: `base-missing`, `secret-in-diff`, `diff-unreadable`.

## Секреты и журнал

Если профиль проекта указывает секрет репозитория (`repositories[].secret` → `secrets[].name`, хранилище `office` или `project`), команды к remote выполняются через механизм `office-secrets`: значение ключа только в окружении команды. Полный вывод — в `.harness/state/<taskId>/<operation>/`, в конверте — ограниченный хвост.
