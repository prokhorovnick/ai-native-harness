# Раннеры Gitea Actions на стендах

Раннеры на трёх стендах развёрнуты и проверены на живых заданиях. Стек сборки выбран — Rust/Slint; тулчейн, `runner.envs` и артефакты по каждому стенду — в `infra-stand-linux/references/build-env.md`, `infra-stand-windows/references/build-env.md`, `infra-stand-macos/references/build-env.md` (проверено конвейером: MR #1 и релиз `v0.1.0`, 6 джоб зелёных ✅). Здесь — то, что от стека не зависит: раннер, метки, запуск, хуки, «сердцебиение», проверка готовности.

Обозначения статуса: ✅ — проверено на стенде; 📄 — взято из спецификации или документации, на стенде не проверялось.

## 1. Общие правила

1. **Режим — `host`.** Контейнеров на стендах нет, задание выполняется прямо на машине раннера ✅.
2. **Метки — собственные:** `ci-linux`, `ci-windows`, `ci-macos` с суффиксом `:host` в `.runner` ✅. Не `ubuntu-latest`/`macos-latest`: чужой workflow, написанный под GitHub, не должен случайно выполниться на нашей машине без изоляции.
3. **Пользователь — отдельный `ci`**: без `sudo` на Linux и macOS, без прав администратора на Windows ✅ (проверено `sudo -l -U ci`, `dseditgroup -o checkmember`, `net user ci`).
4. **Регистрация — на уровне репозитория, не глобальная** ✅. Токен раннера после регистрации лежит в файле `.runner` с правами `0600` ✅.
5. **Окружение тулчейна — в конфиге раннера** (`runner.envs`), а не только системными переменными: служба стартует раньше пользовательской сессии и не видит `.bashrc`. Состав по стендам заполнен и проверен ✅ (раздел 4; полные значения — `infra-stand-linux/references/build-env.md`, `infra-stand-windows/references/build-env.md`, `infra-stand-macos/references/build-env.md`). Важно: act заменяет `PATH` целиком значением из `runner.envs` — системные каталоги включать обязательно ✅.
6. **Версии тулчейна закрепляются на стороне стенда** и обязаны совпадать с задокументированными: на Windows — `RUSTUP_TOOLCHAIN=1.100.1-x86_64-pc-windows-msvc` в `runner.envs`, на Linux и macOS — фиксированные каталоги `<каталог инструментов>/*` ✅. Версию приложения задаёт тег релиза `vX.Y.Z` (см. `version-convention.md`); пилот Slint использовал файл `VERSION`, в новом цикле он не источник истины.
7. **Сторожевой таймер авто-выключения не меняется** ✅ (Linux 30/15/60, macOS 30/70/60, Windows 30 минут). Активность во время задания обеспечивается «сердцебиением» из хуков раннера — это штатная активность, а не отключение правила.
8. **Ничего лишнего:** не ставить docker, гипервизоры, менеджеры VM и GUI-инструменты сборки.
9. **У `gitea-runner` 6.2.1 нет встроенной команды установки службы** ✅: автозапуск настраивается вручную — юнит systemd, LaunchDaemon, задача планировщика Windows.
10. **Конфигурация — `config.yaml`:** `capacity: 1`, `timeout: 3h`, хуки, `workdir_parent` ✅.

## 2. Таблица раннеров

| Стенд | Метка | Режим | Пользователь | Что собирает |
|---|---|---|---|---|
| `<product>-vm-linux` | `ci-linux:host` | host | `ci` | desktop Linux; Android (сборка + smoke в redroid) |
| `<product>-vm-windows` | `ci-windows:host` | host | `ci` | desktop Windows (раннер только для проектов, которым Windows нужна по матрице) |
| `<product>-vm-macos` | `ci-macos:host` | host | `ci` | desktop macOS; iOS (сборка + smoke в симуляторе) |

Платформы, не включённые в матрицу проекта из `knowledge`/notes, не собираются и не получают раннер/джобу. Мобильные smoke-процедуры — `references/platform-tests.md`.

Среды сборки и живой запуск по платформам: desktop — `infra-stand-linux` / `infra-stand-windows` / `infra-stand-macos`; iOS (симулятор) — `infra-build-ios`; Android (redroid) — `infra-build-android`; конвейер и workflow — этот скилл.

`runner.capacity: 1` на каждом стенде ✅: джобы на одном раннере выполняются последовательно.

Таймаут задания — `3h` ✅ (жёсткий предел Gitea `ENDLESS_TASK_TIMEOUT`).

Исторический пилот Slint — 6 джоб (meta, linux, windows, macos, android, ios) на MR #1 и релизе `v0.1.0` ✅. В новом цикле джобы определяются матрицей проекта: `guard` + включённые платформы; Android собирается и проходит smoke в redroid на Linux, iOS — в симуляторе на macOS.

Vault и Gitea живут на tools-сервере проекта; раннеры — на проектных стендах. Кэши: отдельный cache-сервер не нужен. Стенды не эфемерные, кэши сборки лежат в `CARGO_TARGET_DIR`, который задаётся **на джобу в workflow** (`<каталог инструментов>/target/<job>` на Linux/macOS, `C:/ci/target/windows` на Windows) и переживают выключение ✅; глобальный `CARGO_TARGET_DIR` в `runner.envs` не задаётся, иначе перекрывает job env и параллельные джобы конфликтуют. Порог свободного места и правила чистки кэшей — не определены (📄): замеры на большом проекте не делались.

## 3. Установка и регистрация (✅ выполнено на трёх стендах)

Порядок, по которому раннеры уже развёрнуты:

1. Скачать раннер под архитектуру стенда из релизов `https://gitea.com/gitea/runner/releases` и положить в каталог раннера. Версию не угадывать: `latest` не использовать — берётся версия, названная в задаче PM, либо та, что уже стоит на стенде (проверить имя бинарника в каталоге раннера и файл `.runner`). Префикс имени ассета зависит от линии релиза: v0.x — `act_runner-<версия>-<ос>-<арх>`, с v1.0.0 — `gitea-runner-<версия>-<ос>-<арх>`; несовпадение префикса — признак неверной версии. Проверенные URL, размеры и sha256 — подраздел «Проверенные релизы раннера».
2. Создать пользователя `ci` без `sudo` и без прав администратора.
3. Получить токен регистрации из служебного хранилища механизмом `office-key`; значение не печатать и не класть в репозиторий, workflow, логи и отчёты.
4. Зарегистрировать раннер на уровне репозитория: адрес Gitea, токен, имя раннера, метки с суффиксом `:host`.
5. Настроить `config.yaml`: `capacity`, `timeout`, хуки, `workdir_parent`.
6. Настроить автозапуск вручную: встроенной команды установки службы у 6.2.1 нет.
7. Проверить готовность (раздел 6).

Каркас среды сборки по каждому стенду — `infra-stand-linux/references/build-env.md`, `infra-stand-windows/references/build-env.md`, `infra-stand-macos/references/build-env.md` в скиллах `infra-stand-linux`, `infra-stand-windows`, `infra-stand-macos`; состав заполнен по стеку Slint ✅.

### Проверенные релизы раннера

Проверено 2026-12-22: API `gitea.com/api/v1/repos/gitea/runner`, HEAD по ссылкам, скачивание и сверка sha256 с официальным `checksums.txt` релиза ✅. Репозиторий — `gitea.com/gitea/runner`; `gitea.com/gitea/act_runner` отвечает 301 на `gitea/runner` (репозиторий переименован), `gitea.com/act_runner` без владельца — 404 ✅.

| Версия | ОС | Файл и URL | Размер | sha256 |
|---|---|---|---|---|
| v0.2.11 | Windows | [`act_runner-0.2.11-windows-amd64.exe`](https://gitea.com/gitea/runner/releases/download/v0.2.11/act_runner-0.2.11-windows-amd64.exe) | 19 837 440 Б | `4de8d2b0c2a1c19584a3a9a507b96f01baefb0773102ff349e6db3319fba20ea` |
| v0.2.11 | macOS | [`act_runner-0.2.11-darwin-amd64`](https://gitea.com/gitea/runner/releases/download/v0.2.11/act_runner-0.2.11-darwin-amd64) | 19 608 288 Б | `7eb64e46f3f4c2577d25906dfacac61c98d49d9f13c482eff60f145ca62a9945` |
| v0.2.11 | Linux | [`act_runner-0.2.11-linux-amd64`](https://gitea.com/gitea/runner/releases/download/v0.2.11/act_runner-0.2.11-linux-amd64) | 19 157 144 Б | `7a5e833793286bbfd9b59ce682bd41fc3f1c096bae1bb2a09b66ab2f6dacf90c` |
| v6.2.1 | Windows | [`gitea-runner-6.2.1-windows-amd64.exe`](https://gitea.com/gitea/runner/releases/download/v6.2.1/gitea-runner-6.2.1-windows-amd64.exe) | 18 505 216 Б | `2a733d13c892166fc1e339d6f23ef68ba09bc47dddc65795d53e1ff96ffba15e` |
| v6.2.1 | macOS | [`gitea-runner-6.2.1-darwin-amd64`](https://gitea.com/gitea/runner/releases/download/v6.2.1/gitea-runner-6.2.1-darwin-amd64) | 18 343 872 Б | `a1ee6b69f8aeb05cd17c5189a9a9f013d533e6526d50ce7d59e863b95b8ef007` |
| v6.2.1 | Linux | [`gitea-runner-6.2.1-linux-amd64`](https://gitea.com/gitea/runner/releases/download/v6.2.1/gitea-runner-6.2.1-linux-amd64) | 18 055 328 Б | `86e379c4b012f747c764a1e675e53dde6f6b9cccd728d570296f30287b71064e` |

- **v0.2.11** — версия, на которой работают раннеры офиса и стендов (сообщение разработчика, 2026-12-22; на стендах мной не перепроверено 📄). **v6.2.1** — актуальный релиз; ставить его на стенд можно только по задаче PM, а не потому, что он «последний».
- Расхождение: в этом справочнике версия 6.2.1 ранее зафиксирована как проверенная на стендах ✅, по сообщению разработчика на офисе и стендах работает v0.2.11. Перед выбором версии сверить фактический бинарник на стенде и сообщить PM.
- Факт «встроенной команды установки службы у 6.2.1 нет» относится к 6.2.1; для v0.2.11 — 📄, проверить на стенде перед настройкой автозапуска.
- Контрольные суммы — `checksums.txt` в релизе; после скачивания sha256 сверяется, несовпадение — файл не использовать, блокер в отчёте.

## 4. Конфигурация по стендам (✅)

| Что | Linux | Windows | macOS |
|---|---|---|---|
| Каталог раннера | `<каталог инструментов>/gitea-runner/` | `<каталог инструментов>\gitea-runner\` | `<каталог инструментов>/gitea-runner/` |
| Токен раннера | `.runner`, права 0600 | `.runner`, права 0600 | `.runner`, права 0600 |
| Метка | `ci-linux:host` | `ci-windows:host` | `ci-macos:host` |
| `capacity` / `timeout` | 1 / 3h | 1 / 3h | 1 / 3h |
| Автозапуск | systemd `/etc/systemd/system/gitea-runner.service`, `User=ci`, `Restart=always` | задача планировщика `gitea-runner-ci-windows`: `AtStartup`, `RunLevel Limited`, от `ci` | LaunchDaemon `/Library/LaunchDaemons/org.gitea.runner.ci-macos.plist`: `UserName=ci`, `RunAtLoad`, `KeepAlive` |
| Хуки | `ci-keepalive-start.sh` / `ci-keepalive-stop.sh` | `.ps1` с `.cmd`-обёртками | `ci-keepalive-start.sh` / `ci-keepalive-stop.sh` |
| Файл активности | `/run/manage-linux/keepalive` | `C:\ProgramData\manage-windows\keepalive` | `/var/tmp/manage-macos/keepalive` |
| Права для `ci` | правило tmpfiles `f /run/manage-linux/keepalive 0664 tester ci -` | точечный `icacls` только на файл | права на файл |
| Стек | Rust 1.100.1, Node v26.15.1, git 2.47.3 | Rust 1.100.1 MSVC, Node v26.15.1, VS Build Tools 14.44 | Rust 1.100.1, Node v26.15.1, CLT 16.4 |

`runner.envs` заполнены и проверены ✅. Общее: `PATH` (с системными каталогами — act заменяет его целиком), `RUSTUP_HOME`, `CARGO_HOME`; `CARGO_TARGET_DIR` задаётся на джобу в workflow (не в `runner.envs`). В параллельном режиме добавлены `RUSTC_WRAPPER`/`SCCACHE_DIR` (sccache). Отличия: Linux — `CARGO_BUILD_JOBS=2`; Windows — `RUSTUP_TOOLCHAIN=1.100.1-x86_64-pc-windows-msvc` и `MSVC_VCVARS=…\vcvars64.bat`. Полные значения — `infra-stand-linux/references/build-env.md`, `infra-stand-windows/references/build-env.md`, `infra-stand-macos/references/build-env.md`.

## 5. «Сердцебиение» (✅)

1. Хук `job_started` запускает фоновый процесс, который обновляет файл активности раз в 60 секунд ✅.
2. Хук `job_completed` останавливает его ✅ — проверено на реальных заданиях на всех трёх стендах: хук стартует при начале job, обновляет файл раз в 60 секунд, хук завершения отрабатывает после job.
3. **Не проверено:** срабатывание `job_completed` при падении или отмене задания 📄.
4. Если задание не выполняется, файл не обновляется — стенд выключается сам, как и раньше ✅ (проверено сквозным прогоном).
5. Хуки настраиваются в конфиге раннера, а не в workflow-файлах репозитория: их нельзя обойти содержимым репозитория.
6. Изменение порога авто-выключения, его отключение и ослабление запрещены; «сердцебиение» — единственное допустимое средство удержать машину во время работы.

## 6. Проверка готовности

| Что | Статус |
|---|---|
| Раннер зарегистрирован на уровне репозитория и забирает задания | ✅ сквозной прогон на трёх стендах |
| Пользователь `ci` без `sudo` и без прав администратора | ✅ |
| `.runner` с правами 0600, метка с суффиксом `:host` | ✅ |
| `config.yaml`: `capacity: 1`, `timeout: 3h`, хуки, `workdir_parent` | ✅ |
| Автозапуск настроен (systemd / планировщик / LaunchDaemon) | ✅ |
| Поднимается после перезагрузки стенда | 📄 не проверялось |
| «Сердцебиение» на реальных заданиях | ✅ |
| `job_completed` при падении или отмене задания | 📄 не проверялось |
| Авто-выключение не изменено | ✅ |
| Пробное задание со сборкой и артефактами (стек Slint) | ✅ MR #1 и релиз `v0.1.0`: 6 джоб зелёных |

## 7. Отказы и что делать

| Симптом | Причина | Что делать |
|---|---|---|
| Задание висит в `waiting` дольше 5 минут | Диспетчер не сработал или стенд не поднялся | Проверить журнал диспетчера; поднять стенд вручную через MCP и перезапустить прогон |
| Задание отменено посреди сборки | Стенд выключился во время задания (нет «сердцебиения») либо раннер перестал отчитываться | Проверить, что хуки настроены и файл активности обновлялся; перезапустить прогон |
| Задание отменено через сутки | Раннер так и не появился (`ABANDONED_JOB_TIMEOUT`) | То же, что в первой строке |
| Раннер офлайн, стенд включён | Автозапуск раннера не сработал | Перезапустить юнит systemd, задачу планировщика или LaunchDaemon; проверить автозапуск |
| Зависшее задание осталось в истории в статусе `queued` | Gitea 1.27.3 не даёт отменить или удалить незавершённый run через API ✅ | Известное ограничение: диспетчер такое задание игнорирует; повторный прогон запускается новым коммитом или тегом |
| Сборка упала по нехватке места | Кэши разрослись | Очистить кэши, проверить пороги свободного места |
| Скачивание раннера отвечает 404 | Неверный владелец, репозиторий или версия в адресе | Сверить адрес по схеме `gitea.com/<владелец>/<репозиторий>` (раннер — `gitea.com/gitea/runner`; `gitea/gitea/act_runner` — 301 на него, `gitea.com/act_runner` без владельца — 404) и префикс имени файла (`act_runner-` в v0.x, `gitea-runner-` с v1.0.0); путь не выдумывать. Адрес не подтверждён — блокер в отчёте с фактами |
| Запуск из форка не стартует | Требуется подтверждение | Подтвердить прогон в интерфейсе Gitea; для веток в том же репозитории не требуется |

## 9. Пилот 2026-12-24: проверенные факты (Gitea 28.5.0, runner 6.2.1)

> **Статус окружения:** 2026-12-24 тестовые серверы, ключи, группы безопасности, сеть и DNS-запись пилота удалены по решению заказчика без переноса. Факты ниже — проверенная процедура, а не наличие стендов: для новых прогонов инфраструктуру нужно развернуть заново.

- ✅ Gitea 28.5.0 на `<tools-сервер>:3000` (SQLite, systemd), Vault 2.2.3 (file storage, KV `secret/ci/pilot`), `ci-wake` на `<tools-сервер>`; раннеры на стендах, пользователь `ci` без sudo/admin.
- ✅ Метка в конфиге раннера — `ci-linux:host`/`ci-macos:host`/`ci-windows:host`, но в `runs-on` workflow пишется **без суффикса**: `ci-linux`, `ci-macos`, `ci-windows` (Gitea API показывает метку `ci-linux`; шаблоны `templates/*.yml` исправлены).
- ✅ Linux/Android: `<каталог инструментов>/{cargo,rustup,target,node}`, `CARGO_TARGET_DIR=<каталог инструментов>/target`; сборочные скрипты обязаны использовать `$CARGO_TARGET_DIR`, а не `./target`; Android `adb` без `-s` падает при двух алиасах redroid (`emulator-5554` и `localhost:5555`); в `pipefail`-скриптах не использовать `printf | grep -q` (SIGPIPE), только `grep -q <<< "$RESP"`.
- ✅ macOS: в LaunchDaemon раннера PATH должен начинаться с `<каталог инструментов>/cargo/bin:<каталог инструментов>/node/bin`; `DEVELOPER_DIR` в `runner.envs` не задавать — иначе Apple git вызывает `xcodebuild -license check`; `xcrun`/`xcodebuild`-шимы могут зависать, поэтому в скриптах iOS использовать прямой `/Library/Developer/PrivateFrameworks/CoreSimulator.framework/Versions/A/Resources/bin/simctl`; `/usr/bin/python3` на стенде тоже может уходить в Xcode-шимы — служебные правки делать shell-инструментами (`PlistBuddy`, `sed`). После загрузки macOS XProtect ~8–10 минут сканирует Xcode: джобы ждут на `Prepare all required actions` — это инфраструктурный сбой, не провал теста. Для пользователя `ci` нужен готовый `~/Library/Developer/CoreSimulator/Devices` (скопировать инициализированный device set пользователя `tester`).
- ✅ Windows: без MinGit (`<каталог инструментов>\git\cmd`) раннер не может скачать actions; MinGit нужен и в PATH демона, и в `runner.envs`; Node (`<каталог инструментов>\node`, `node_download: false`), PowerShell (`C:\Windows\System32\WindowsPowerShell\v1.0`), `runner.file` абсолютный путь (иначе task не находит `.runner` из `System32`), пользователю `ci` нужно право `SeBatchLogonRight` (иначе `schtasks /Run` даёт `267011`), `Set-ExecutionPolicy LocalMachine Bypass` или запуск PowerShell через `cmd`; раннер-демон запускается обёрткой `start-runner.cmd` с PATH. Сборка `x86_64-pc-windows-gnu` через MinGW, smoke вернул HTTP 200 OK, артефакт `windows-check`/`windows-release` загружен.
- ✅ Параллельный режим (v0.1.2): Linux-стенд `skyhost.vds-8` 4 vCPU/8 ГБ/70 ГБ, `capacity: 2`; macOS `capacity: 2`; Windows `capacity: 1`; `max_active_stands=3`; `guard` и платформы стартуют параллельно (без `needs: guard`); `CARGO_TARGET_DIR` задаётся на джобу в workflow, глобальный в `runner.envs` убран; `sccache 0.23.0` (`RUSTC_WRAPPER`, `SCCACHE_DIR`) на Linux/macOS/Windows; Windows Defender-исключения `<каталог инструментов>`, `<каталог инструментов>\git`, `<каталог инструментов>\target`, `<каталог инструментов>\work`. Замеры: холодный MR 10 мин 19 с (macOS XProtect 8 мин 37 с), тёплый MR 1 мин 42 с, тёплый релиз v0.1.2 1 мин 06 с; узкое место тёплого прогона — Windows (checkout + cargo startup).
- ✅ iOS-ограничение пилота: обе цели (`x86_64-apple-ios`, `aarch64-apple-ios`) собраны, но smoke в симуляторе от пользователя `ci` завис на `simctl bootstatus` (`Waiting on BackBoard`) — iOS исключён из `RELEASE_PLATFORMS`, не считается проверенным; подробности в `docs/processes/pilot-ci-report.md`.
