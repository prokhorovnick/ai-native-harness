# Управление и авто-выключение

Обозначения статуса: ✅ — проверено в пилоте; 📄 — взято из спецификации, не проверялось; 📚 — взято из внешних источников, не проверялось.

Раздел 1 — мост `macos` собран и проверен на реальном инстансе в части операций питания. Раздел 2 (авто-выключение) — 📄: на машине не настраивался и не проверялся. Каждое действие при первом выполнении проверяется и только потом попадает в скилл как проверенное.

## 1. MCP-сервер `macos` — собран ✅, проверен частично

Мост лежит в офисе: `~/.local/share/manage-macos/bridge/` — `server.mjs` (MCP-сервер по stdio, 14 инструментов), `lib/openstack.mjs` (Keystone-токен, каталог, статус, `os-start`, `os-stop`), `lib/ssh.mjs` (ssh/scp без локальной оболочки), `lib/vnc.mjs` (одна rfb2-сессия, снимок, ввод), `lib/guard.mjs` (проверки готовности SSH/VNC, `who`, чтение `idle-shutdown.json`). Зависимости зафиксированы: `@modelcontextprotocol/sdk` 1.32.2, `rfb2` 1.1.0, `pngjs` 7.0.0.

Состав операций: `vm_status`, `vm_start`, `vm_stop`, `vm_keepalive`, `run`, `files`, `upload`, `download`, `screenshot`, `click`, `type`, `key`, `scroll`, `app`. В OpenCode имена получают префикс `macos_`.

Как устроен: три канала — OpenStack API (питание), SSH (команды, файлы), VNC через `rfb2` (экран и ввод). Любой инструмент, кроме `vm_status`, сам включает машину и ждёт готовности.

Конфигурация моста — `~/.config/manage-macos/config.json`: `server_id`, имя, IP, `os_region`, `idle_minutes`, `start_timeout_seconds`, `tool_timeout_ms`, параметры SSH/VNC. Секреты — `~/.config/manage-macos/secrets.json` (0600), в конфиг OpenCode не попадают.

### Что проверено на реальном инстансе ✅

- Запуск по stdio и список инструментов: `listTools` возвращает 14 инструментов.
- `vm_status` на выключенной машине: `SHUTOFF`, `ssh_ready: false`, `vnc_ready: false`; машину не включает.
- `vm_start`: машина перешла в `ACTIVE`; SSH не готов, через `start_timeout_seconds` вызов вернул ошибку с понятным JSON; вызов ограничен таймаутом конфигурации, зависания нет.
- `vm_stop`: SSH недоступен — выполнен fallback на `os-stop`, `graceful: false`, машина выключена.
- `vm_status` после остановки: снова `SHUTOFF`, `ssh_ready: false`.

### Что не проверено

- Операции `vm_keepalive`, `run`, `files`, `upload`, `download`, `screenshot`, `click`, `type`, `key`, `scroll`, `app` на реальном инстансе возвращают понятную ошибку (SSH не готов) и на живой macOS не проверены: SSH (22) и Screen Sharing (5900) недоступны, Setup Assistant не пройден, пользователь `tester` не создан. После серии ошибок сервер продолжает работать.
- Экран и ввод через VNC на живой macOS не проверялись.
- Управление по SSH и VNC на этой машине сейчас недоступно.

Регистрация для `meta` (глобальный конфиг OpenCode): сервер `macos`, команда `["/usr/local/bin/node", "/home/openchamber/.local/share/manage-macos/bridge/server.mjs"]`, `cwd` — каталог моста, `pool: true`, `timeout.execution: 3600000`. Необязательные переменные окружения: `MANAGE_MACOS_CONFIG_DIR`, `MANAGE_MACOS_LOG_LEVEL`. Секреты в конфиг OpenCode не попадают.

Зависимость от клавиатуры: `type` и `key` идут через PS/2-клавиатуру, `click` — через PS/2-мышь. Пока блокер не решён (см. `references/known-issues.md`) и постустановка не выполнена, эти операции на машине работать не будут.

## 2. Авто-выключение — правило стенда 📄

Правило: машина выключается сама после 30 минут простоя. **Машина без настроенного и проверенного авто-выключения не считается развёрнутой.**

Механизм: `LaunchDaemon` `/Library/LaunchDaemons/com.manage-macos.idle-shutdown.plist` (root, `RunAtLoad=true`, `StartInterval=60`) запускает `/usr/local/sbin/manage-macos-idle-shutdown.sh`; настройки — `/Library/Application Support/manage-macos/idle-shutdown.json` (`idle_minutes: 30`, `cpu_threshold_percent: 15`, `grace_seconds: 60`). Перед выключением — минута ожидания с предупреждением `wall`; `shutdown -h now`.

Признаки активности (любой из них):

- ввод с клавиатуры или мыши, включая синтетический через VNC: `ioreg -c IOHIDSystem` → `HIDIdleTime` меньше 60 секунд;
- установленное соединение SSH (порт 22) или VNC (порт 5900): `netstat -an -p tcp`, состояние `ESTABLISHED`;
- команда, запущенная через мост: файлы в `/var/tmp/manage-macos/active/`;
- файл `/var/tmp/manage-macos/keepalive`, изменённый менее `idle_minutes` минут назад;
- средняя загрузка за минуту ≥ 15 % от числа ядер (`sysctl -n vm.loadavg`, `sysctl -n hw.ncpu`).

Проверка перед сдачей: при `idle_minutes: 2` машина уходит в SHUTOFF за 4–5 минут простоя; при `idle_minutes: 2` она остаётся ACTIVE во время команды `sleep 420`, при открытом SSH-сеансе, при кликах мышью раз в 90 секунд и при нагрузке CPU; затем вернуть `30`.
