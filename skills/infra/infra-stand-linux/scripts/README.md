# Скрипты скилла `manage-linux`

Исходники развёртывания стенда `*-vm-linux`, файлы гостя и исходники MCP-моста `linux`. Скопированы без изменений из `design/2026-12-19-linux-vm/scripts/` (эта работа `developer`).

Обозначения статуса: ✅ — проверено на практике; 📄 — заявлено, на этой платформе не проверялось.

Секретов и их значений в каталоге нет: скрипты читают доступы из `~/.config/manage-linux/secrets.json`, которого в репозитории нет; в коде встречаются только имена полей (`os_auth_url`, `os_username`, `os_password`, `os_project_id`, `os_region`). Приватных ключей, `secrets.json` и паролей в копии нет.

## Порядок применения

1. `ensure_access.py` — доступ: группа безопасности, ключевая пара, порт.
2. `create_server.py` — сервер из образа с `user_data`.
3. `deploy_guest.sh` — файлы гостя и `install.sh` на машине.
4. Мост: файлы `bridge/` в `~/.local/share/manage-linux/bridge/` и `npm ci` в этом каталоге. Каталоги моста и конфигурации переопределяются переменными `STAND_BRIDGE_ROOT`, `STAND_CONFIG_ROOT` и `MANAGE_LINUX_CONFIG_DIR`.

Полное пересоздание стенда с нуля этими скриптами из этой копии проверено на практике (✅): доступ, сервер, гость и мост создаются на чистом облаке; после холодной перезагрузки службы восстанавливаются, авто-выключение и пробуждение работают. Копия сверена с исходниками `developer` побайтно.

## Корневые скрипты развёртывания

- `os_cloud.py` — помощник OpenStack API (CloudCore): Keystone-токен, каталог, вызовы `compute`/`network`/`image`/`volumev3`/`placement`/`identity`. Читает `~/.config/manage-linux/secrets.json`; каталог конфигурации переопределяется `MANAGE_LINUX_CONFIG_DIR`, каталог состояния (токен и каталог сервисов) — `MANAGE_LINUX_STATE_DIR` (по умолчанию `/tmp/opencode`).
- `ensure_access.py` — идемпотентно создаёт группу безопасности `linux-vm` (входящие tcp 22 и icmp только с IP офиса), ключевую пару `linux-vm` и порт `<product>-vm-linux` в сети `Internet-18`; печатает ID порта и IP.
- `create_server.py` — создаёт сервер из образа `Debian-13-amd64` на флейворе `skyhost.vds-4`, подключает порт, передаёт `user_data` (пользователь `tester`, SSH только по ключу, `sudo` без пароля, `manage-mtu.service` с MTU 1400 и отключением IPv6 на каждом интерфейсе), пишет `~/.config/manage-linux/config.json` (0600). Если сервер с таким именем уже есть — только печатает его состояние и обновляет конфиг.
- `deploy_guest.sh` — архивирует каталог `guest`, заливает его на машину по SSH и запускает `guest/install.sh` от root. Адрес машины по умолчанию `<IP стенда>`; для другого адреса (после пересоздания стенда с новым IP) задать `MANAGE_LINUX_HOST`. Ключ и `known_hosts` — `MANAGE_LINUX_KEY`, `MANAGE_LINUX_KNOWN_HOSTS`.

Корневые скрипты лежат рядом с `guest/` и `bridge/` намеренно: `create_server.py` и `ensure_access.py` импортируют `os_cloud` из своего же каталога, а `deploy_guest.sh` архивирует каталог `guest`, находящийся рядом с ним. Перекладывать их в подкаталог нельзя.

## `guest/` — файлы, которые ставятся на машину

Имена файлов менять нельзя: `install.sh` раскладывает их по путям на машине.

- `install.sh` — ставит пакеты, файлы гостя, `sudoers`, настройку SSH (только по ключу), включает linger, службу X-сессии и таймер авто-выключения.
- `manage-linux-session.service` — пользовательская служба X-сессии.
- `manage-linux-session.sh` — запуск `Xvfb :99 1280x800x24` и `openbox` (сразу после готовности X), сессионная шина D-Bus, журнал `/home/tester/.manage-linux/session.log`.
- `manage-linux-x` — обёртка окружения X-сессии для команд моста.
- `manage-linux-run` — обёртка команды с файлом активности (`flock` в `/run/manage-linux/active/`).
- `manage-linux-idle-shutdown.sh` — сторожевой таймер авто-выключения: признаки активности, окно отмены `grace_seconds`, `systemctl poweroff`.
- `manage-linux-idle-shutdown.service`, `manage-linux-idle-shutdown.timer` — служба и таймер раз в минуту (`OnCalendar=*-*-* *:*:00`).
- `etc-manage-linux-idle-shutdown.json` — настройки: `idle_minutes: 30`, `cpu_threshold_percent: 15`, `grace_seconds: 60`, `check_x_idle: true` (на машине — `/etc/manage-linux/idle-shutdown.json`).
- `manage-linux.tmpfiles.conf` — создание `/run/manage-linux` и `/run/manage-linux/active` при загрузке.
- `sudoers-manage-linux` — `sudo` без пароля для `tester` (на машине ставится как `/etc/sudoers.d/manage-linux` с правами 440).

## `bridge/` — исходники MCP-моста

- `server.mjs` — MCP-сервер (stdio), 19 инструментов: `vm_status`, `vm_start`, `vm_stop`, `vm_keepalive`, `run`, `files`, `upload`, `download`, `screenshot`, `screen_info`, `click`, `move`, `drag`, `scroll`, `type`, `key`, `windows`, `app`, `logs`.
- `lib/openstack.mjs` — Keystone-токен, статус сервера, `os-start`, `os-stop`.
- `lib/ssh.mjs` — ssh/scp без локальной оболочки, таймауты.
- `lib/x11.mjs` — `xdotool`, `maim`, `wmctrl`, `xclip`, снимок экрана.
- `lib/guard.mjs` — `ensureReady()` (пробуждение по требованию, повторный запуск при уходе машины в `SHUTOFF` во время ожидания — не более одного раза за вызов), `vm_status`, проверки готовности SSH и X.
- `lib/limits.mjs` — дедлайны, таймауты, обрезка вывода.
- `package.json`, `package-lock.json` — зависимости: `@modelcontextprotocol/sdk@1.32.2`.

## Контрольные суммы копии

Сверены с отчётом об исправлении (`design/2026-12-19-linux-vm/07-idle-shutdown-fix-report.md`); те же файлы установлены в офисе (`~/.local/share/manage-linux/bridge/`) и на стенде (сторожевой таймер):

| Файл | sha256 |
|---|---|
| `bridge/server.mjs` | `cba4a10a43f10aab375ea8fa35f131b03a4f1cb9a3747a984546daa24490a894` |
| `bridge/lib/guard.mjs` | `56aa6d79dadd253c146d3db977bd48aa4f321a44ca25101b4fc932eaa5950b50` |
| `bridge/lib/limits.mjs` | `4b41b63bbf3f7e87392b584396d583ef201e0659e824f94a5c70518067992d5b` |
| `bridge/lib/openstack.mjs` | `93ef6485282ad38fb569b56d873b1e280ab425ab4927de57d986ae1fb56cd9a2` |
| `bridge/lib/ssh.mjs` | `f95c638681a061f94c0efc7958a808e225ad8e0633650b6ddd0dd192c02c2953` |
| `bridge/lib/x11.mjs` | `47bfba82ebb21db9ddd025e5710082c3a6cd3aa00920515918e1a1455bce1654` |
| `bridge/package.json` | `fae8dfc76d9de2c314e8351d0027297ad971afc5436beab7972d12c0a7d1b120` |
| `guest/manage-linux-idle-shutdown.sh` | `170a7927361722bcf6d017a4bd1c10cbcd3171d47e2a328aa9caf74a3099980c` |

## Чего в копии нет

`node_modules` (зависимости моста ставятся `npm ci` в каталоге установки), `secrets.json`, приватных ключей, `known_hosts`, каталогов состояния. Пустые каталоги `guest/systemd` и `guest/user-systemd` из исходников не переносились — файлов в них нет.
