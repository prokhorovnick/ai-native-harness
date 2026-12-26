# Установка и инициализация в двух проектах (W2.07)

Установщик: `/home/openchamber/.local/share/ai-native-deploy/platform/office/bin/office-hire`. Источник харнесса: `/data/projects/ai-native-harness` (SHA `2c886dd`).
Офис не затрагивался: проекты созданы во временном каталоге.

## zephyr — профиль `web`, стек `rust`

- Путь: `/tmp/w2-install-fcb0dnvz/a/zephyr`
- Установка: выполнена, office-hire: файлов установлено: 250
- Обнаружено: стек `rust`, сборка `cargo`, ветка `main`, remote `https://gitea.example/zephyr/zephyr.git`
- Профиль: `init` — `ready`, `show` — `ready`, окружения: {'environment:prod': 'ready', 'environment:stand-linux': 'ready'}
- `doctor`: статус `missing`, блокеры: tool:rustc, tool:cargo, ci, предел стендов 1 (profile)
- Проверки: `profile` ready, `environment:prod` ready, `environment:stand-linux` ready, `stack` ready, `tool:rustc` missing, `tool:cargo` missing, `lock` ready, `repository` ready, `ci` missing, `build-command` ready, `stand:linux` ready
- Повторная инициализация: отказ без `--force` — True, с `--force` — True, профиль побайтно тот же — True, дерево проекта не изменено — True
- Повторная установка: выполнена, изменённых файлов — False

## pulsar-lib — профиль `library`, стек `typescript`

- Путь: `/tmp/w2-install-fcb0dnvz/b/deep/nested/pulsar-lib`
- Установка: выполнена, office-hire: файлов установлено: 250
- Обнаружено: стек `typescript`, сборка `npm`, ветка `main`, remote `https://github.com/example/pulsar-lib.git`
- Профиль: `init` — `ready`, `show` — `ready`, окружения: нет
- `doctor`: статус `ready`, блокеры: нет, предел стендов 1 (profile)
- Проверки: `profile` ready, `stack` ready, `tool:node` ready, `tool:npm` ready, `lock` ready, `repository` ready, `ci` ready, `build-command` ready
- Повторная инициализация: отказ без `--force` — True, с `--force` — True, профиль побайтно тот же — True, дерево проекта не изменено — True
- Повторная установка: выполнена, изменённых файлов — False
