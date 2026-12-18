# Управление и авто-выключение

Весь раздел — 📄: на этой платформе не проверялся. Мост не собирался, постустановка не выполнялась. Каждое действие при первом выполнении проверяется и только потом попадает в скилл как проверенное.

Обозначения статуса: ✅ — проверено в пилоте; 📄 — взято из спецификации, не проверялось; 📚 — взято из внешних источников, не проверялось.

## 1. MCP-сервер `macos` 📄

Состав операций: `vm_status`, `vm_start`, `vm_stop`, `vm_keepalive`, `run`, `files`, `upload`, `download`, `screenshot`, `click`, `type`, `key`, `scroll`, `app`. В OpenCode имена получают префикс `macos_`.

Как устроен: мост на Node в офисе (`~/.local/share/manage-macos/bridge/server.mjs`), три канала — OpenStack API (питание), SSH (команды, файлы), VNC через `rfb2` (экран и ввод). Любой инструмент, кроме `vm_status`, сам включает машину и ждёт готовности.

Регистрация для `meta` (глобальный конфиг OpenCode): сервер `macos`, команда `["/usr/local/bin/node", "/home/openchamber/.local/share/manage-macos/bridge/server.mjs"]`, `cwd` — каталог моста, `pool: true`, `timeout.execution: 3600000`. Необязательные переменные окружения: `MANAGE_MACOS_CONFIG_DIR`, `MANAGE_MACOS_LOG_LEVEL`. Секреты в конфиг OpenCode не попадают.

Зависимость от клавиатуры: `type` и `key` идут через PS/2-клавиатуру, `click` — через PS/2-мышь. Пока блокер не решён (см. `references/known-issues.md`), эти операции на машине работать не будут.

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
