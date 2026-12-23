# Управление стендом `*-vm-linux`: мост `linux`, таймауты, авто-выключение

Факты ниже — с развёрнутого стенда `broker-vm-linux` (Debian 13, `31.57.19.4`), декабрь 2026, с учётом исправления окна отмены и устойчивости моста. Обозначения статуса: ✅ — проверено на практике; 📄 — заявлено, на этой платформе не проверялось; 📚 — из внешних источников.

## MCP-сервер `linux` (✅)

- Расположение: `~/.local/share/infra-stand-linux/bridge/` — `server.mjs`, `lib/{openstack,ssh,x11,guard,limits}.mjs`, `package.json`, `package-lock.json`; зависимость `@modelcontextprotocol/sdk@1.32.2`.
- Конфигурация: `~/.config/infra-stand-linux/config.json` (0600) — `name`, `server_id`, `ip`, `os_region`, `idle_minutes`, `start_timeout_seconds` (300), `tool_timeout_ms` (180000), `call_deadline_ms` (540000), `ssh` (`host`, `port`, `user`, `key`, `known_hosts`), `display` (`:99`), `paths` (`work_dir`, `keepalive`, `active_dir`).
- Секреты: `~/.config/infra-stand-linux/secrets.json` (0600) — `os_auth_url`, `os_username`, `os_password`, `os_project_id`, `os_region`. Приватный ключ — `~/.config/infra-stand-linux/id_ed25519` (0600).
- 19 инструментов, все проверены на стенде.

| Инструмент | Что делает |
|---|---|
| `vm_status` | Состояние: `status`, `ip`, `ssh_ready`, `x_ready`, `idle_shutdown_minutes`, `uptime_seconds`. Машину **не включает** |
| `vm_start` | Включить машину и дождаться `ACTIVE` + SSH + X |
| `vm_stop` | Выключить: штатное выключение по SSH, при неудаче — `os-stop` через API |
| `vm_keepalive` | Обновить `/run/infra-stand-linux/keepalive` на `idle_minutes` |
| `run` | Команда от `tester` (`as_root: true` — от root); `timeout_seconds` 1–900 (по умолчанию 120), `keepalive` по умолчанию `true`; возвращает `exit_code`, `stdout`, `stderr` (до 64 КБ каждый), `duration_ms`, `timed_out` |
| `files` | `list`/`read`/`write`/`mkdir`/`remove`/`search` по текстовым файлам |
| `upload`, `download` | Копирование файла между офисом и машиной по scp |
| `screenshot` | Снимок корневого окна X (`maim`, запасной — ImageMagick); `format: "jpeg"` и `max_width` уменьшают ответ |
| `screen_info` | Дисплей, размер, глубина, оконный менеджер |
| `click`, `move`, `drag`, `scroll` | Ввод мышью |
| `type`, `key` | Ввод текста (`method: "clipboard"` — для русского и длинного текста) и сочетаний клавиш |
| `windows` | Список окон, фокус, геометрия |
| `app` | `launch` (с `wait_for_title` — поиск окна и по заголовку, и по классу), `list`, `kill` |
| `logs` | Последние строки журнала systemd: `unit` — `idle-shutdown`, `session`, `system` или любое имя |

Правила работы с мостом:

- Только `vm_status` не будит машину; любой другой инструмент сам включает выключенную машину и ждёт готовности.
- Операции экрана и ввода выполняются последовательно.
- `run` с `keepalive: true` держит файл активности (`flock`) на время команды; короткий вызов моста после `ensureReady` обновляет `/run/infra-stand-linux/keepalive` (кроме `run` с `keepalive: false`).

## Пробуждение по требованию (✅)

`ensureReady()`: статус в Nova → при `SHUTOFF`/`STOPPED` `os-start` и ожидание `ACTIVE` (до 120 с) → ожидание SSH (до `start_timeout_seconds` = 300 с) → ожидание X-сессии (до 60 с). Параллельные вызовы используют один общий промис.

С конца 2026 года (исправление устойчивости): при каждой неудачной пробе SSH/X мост перепроверяет статус сервера в Nova; если машина ушла в `SHUTOFF`/`STOPPED` во время ожидания — **один раз за вызов** выполняется `os-start`, ожидание `ACTIVE` и ожидание продолжается. При повторном уходе в `SHUTOFF` или неудачном перезапуске возвращается ошибка «машина выключилась во время ожидания …» в пределах общего дедлайна 540 с.

Измерено:

| Вызов | Время | Результат |
|---|---|---|
| `vm_status` при `SHUTOFF` | 0,96–1,1 с (через зарегистрированный сервер — 625 мс и 249 мс) | машина не включается |
| `vm_start` из `SHUTOFF` | 29,9–33 с | `ACTIVE`, `ssh_ready`, `x_ready` |
| `screenshot` из `SHUTOFF` | 37,0 с | снимок получен |
| `run` из `SHUTOFF` | 31,6 с (через зарегистрированный сервер — 36,1 с) | команда выполнена |
| `vm_stop` | 24,5 с | `{"status":"SHUTOFF","graceful":true}` |
| Гонка: машина погасла во время ожидания SSH | 81,2 с | вызов вернул результат, машина поднята повторно (1 раз за вызов) |

## Таймауты (✅)

| Что | Значение | Проверено |
|---|---|---|
| Вызов инструмента по умолчанию (`tool_timeout_ms`) | 180 с | — |
| `run` | 120 с по умолчанию, максимум 900 с | `run "sleep 1000"` вернул `timed_out: true`, `exit_code: 124` за 121,9–122,0 с; процесс на машине снят, файл активности удалён, машина осталась `ACTIVE` |
| Подключение по SSH | 10 с | — |
| Ожидание SSH после старта (`start_timeout_seconds`) | 300 с | вызов к машине с закрытым портом 22 вернул понятную ошибку через 301,9–303,9 с (в пределах общего дедлайна) |
| Ожидание X-сессии | 60 с | — |
| Общий дедлайн вызова (`call_deadline_ms`) | 540 с | в пределах дедлайна |
| В конфиге OpenCode | `timeout.execution: 600000` | по документации OpenCode; регистрацию делает `meta` |

Почему не час: урок стенда Windows — мост висел ~35 минут на вызове к выключенной машине. У стенда Linux таймаут выполнения в конфиге OpenCode — 10 минут, это осознанно.

## Авто-выключение (✅)

Механизм на машине: `/usr/local/sbin/manage-linux-idle-shutdown.sh`, служба и таймер `manage-linux-idle-shutdown` (раз в минуту, `OnCalendar=*-*-* *:*:00`), настройки `/etc/infra-stand-linux/idle-shutdown.json` (`idle_minutes: 30`, `cpu_threshold_percent: 15`, `grace_seconds: 60`, `check_x_idle: true`).

Признаки активности (любой из них держит машину включённой):

- установленное TCP-соединение к порту 22;
- файлы в `/run/infra-stand-linux/active/` с живой блокировкой `flock` (файлы без блокировки удаляются);
- файл `/run/infra-stand-linux/keepalive` моложе `idle_minutes`;
- простой X-сессии меньше 60 с по `xprintidle`;
- средняя загрузка за минуту ≥ 15 % от числа ядер.

### Окно отмены

`shutdown -h +1` не используется: `/run/nologin` в окне ожидания не создаётся, поэтому новый SSH-вход и новый вызов моста в окне отмены выполняются.

При достижении `idle_minutes` на тике таймера:

- в `/run/infra-stand-linux/shutdown-pending` пишется `date +%s`;
- в журнал — `idle threshold reached: shutdown in <grace_seconds> s unless activity appears`;
- `wall` предупреждает о выключении через `<grace_seconds>`.

На следующем тике:

- если активность есть — `shutdown-pending` удаляется, для совместимости вызывается `shutdown -c 2>/dev/null || true`, в журнале `activity detected (<причина>) - cancelling`;
- если активности нет и `now - pending_ts >= grace_seconds` — в журнале `no activity in grace window: powering off`, затем `systemctl poweroff`;
- иначе (при `grace_seconds` больше минуты) — `shutdown pending: <elapsed>s of <grace>s grace elapsed`.

`grace_seconds` из конфигурации задаёт окно отмены; при `grace_seconds: 60` выключение происходит на первом тике после истечения 60 с.

Короткий вызов моста (`linux_run "true"`, `linux_screenshot` и другие) после `ensureReady` обновляет `/run/infra-stand-linux/keepalive`, поэтому активность в окне отмены видна сторожу на следующем тике, даже если вызов завершился между тиками. Открытая SSH-сессия и свежий `vm_keepalive` видны сторожу напрямую.

### Измеренные времена (✅)

| Сценарий | Результат |
|---|---|
| Порог `idle_minutes: 2`, без активности | `SHUTOFF` через 213 с (повторный замер — 204–220 с): порог 120 с + окно 60 с + минутная сетка + штатное выключение |
| Полный цикл при `idle_minutes: 30` | `SHUTOFF` через 32 мин 24 с (1944 с от сброса активности) — укладывается в 31–33 минуты |
| Удержание активностью при пороге 2 минуты | машина остаётся `ACTIVE`: команда `sleep 420`, открытая SSH-сессия, клики мышью раз в 90 с, нагрузка CPU, свежий `keepalive` |
| Новый вход в окно отмены | `linux_run "true"` в окне отмены выполнился (2,1 с, `exit_code: 0`), `/run/nologin` отсутствует, на следующем тике `activity detected ( keepalive) - cancelling`, машина осталась `ACTIVE` |
| Существующая активность в окне отмены | открытая SSH-сессия: на тике `activity detected ( ssh-tcp) - cancelling`, машина `ACTIVE` |

`xprintidle` и синтетический ввод (✅): `xdotool mousemove/click/type/key` сбрасывает счётчик простоя (до клика 10 663 мс, после — 212 мс). Наблюдение: `xdotool getmouselocation` тоже сбрасывает счётчик; в мосте таких вызовов нет.

### Проверка перед сдачей

Правило: **машина без настроенного и проверенного авто-выключения через 30 минут простоя не считается развёрнутой.** Проверяются все пункты:

1. Механизм настроен: `linux_run "systemctl is-active manage-linux-idle-shutdown.timer"` → `active`; `linux_run "cat /etc/infra-stand-linux/idle-shutdown.json"` → `idle_minutes: 30`.
2. Быстрая проверка порога: выставить `idle_minutes: 2`, перезапустить таймер, машину не трогать, статус смотреть только через API. Ожидание — `SHUTOFF` примерно через 3,5–3,7 минуты.
3. Активность удерживает машину (при пороге 2 минуты): `linux_run "sleep 420"`, открытая SSH-сессия, клики раз в 90 секунд, нагрузка CPU, `linux_vm_keepalive` — во всех случаях `ACTIVE`.
4. Новый вход в окно отмены: дождаться в журнале `idle threshold reached`, в эту минуту вызвать `linux_run "true"` (или `linux_screenshot`), затем `linux_run "ls -l /run/nologin"`. Ожидание — вызов без ошибки, файла `/run/nologin` нет, машина `ACTIVE`, в журнале `activity detected … cancelling`.
5. Существующая активность в окне отмены: открытая SSH-сессия или свежий `keepalive` в минуту ожидания — машина остаётся `ACTIVE`.
6. Полный цикл: вернуть `idle_minutes: 30`, перезапустить таймер, машину не трогать. Ожидание — `SHUTOFF` через 31–33 минуты.
7. Журнал сторожа: `linux_logs unit=idle-shutdown` — только записи о проверках, окне отмены и выключении, без ошибок.

Порог возвращать на 30 после быстрых проверок; файлы `/run/infra-stand-linux/shutdown-pending` и `/run/infra-stand-linux/keepalive` на стенде после проверок не остаются.

## Регистрация в OpenCode

- Регистрацию MCP-сервера `linux` выполняет `meta` по заказу PM; фрагмент конфигурации и `ORDER.md` готовит `developer`. Самому конфиг не править.
- Зарегистрированная команда сервера: `node /home/openchamber/.local/share/infra-stand-linux/bridge/server.mjs`; таймаут выполнения — `timeout.execution: 600000`.
- Статус (✅, по отчёту `meta`; отчёта в файлах репозитория нет): сервер `linux` зарегистрирован в глобальном конфиге OpenCode, блок совпадает с артефактом, права файла конфигурации `444`, простоя офиса не было, `tools.linux.vm_status` отвечает.
- **После правки файлов моста зарегистрированный процесс держит старую версию кода.** Новый код на диске не подхватывается сам: нужен перезапуск процесса. Это делает `meta` по заказу PM — через HTTP API OpenCode (disconnect/connect), без перезапуска офиса. Проверка после переподключения — `tools.linux.vm_status`. Симптом и порядок — `references/known-issues.md`.
