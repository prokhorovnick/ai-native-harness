# Развёртывание и пересоздание стенда `*-vm-linux`

Факты ниже — с развёрнутого стенда `broker-vm-linux` (Debian 13, `31.57.19.4`), декабрь 2026. Обозначения статуса: ✅ — проверено на практике; 📄 — взято из спецификации или заявлено, на этой платформе не проверялось; 📚 — из внешних источников, не проверялось.

Скрипты лежат в `scripts/`; назначение каждого файла и порядок применения — `scripts/README.md`.

## Что получится (✅)

Сервер `broker-vm-linux` в CloudCore: образ `Debian-13-amd64`, флейвор `skyhost.vds-4` (4 vCPU / 4 ГБ / 60 ГБ), сеть `Internet-18`, группа безопасности `linux-vm` (входящие tcp 22 и icmp только с `31.57.19.181/32`), ключевая пара `linux-vm`, пользователь `tester` (SSH только по ключу, `sudo` без пароля), X-сессия `Xvfb :99 1280×800×24` + `openbox`, сторожевой таймер авто-выключения.

Метаданные сервера: `managed_by=infra-stand-linux`, `kind=standard`.

## Факты о платформе и образе (✅)

- **Администратор образа по умолчанию — `debian`** (`system_info.default_user.name` в `/etc/cloud/cloud.cfg`, `sudo` без пароля, ключ из Nova). При `user_data` с явным `users: [tester]` учётная запись `debian` **не создаётся**: в системе есть `tester` и `root` с заблокированным паролем.
- **`cloud-init` есть, версия 25.1.4**, datasource `DataSourceOpenStackLocal [net,ver=2]`, статус `done` (degraded из-за единственной устаревшей записи `manage_etc_hosts: template` в образе, ошибок нет). `user_data` передаётся в base64 при создании сервера и отрабатывает: создание пользователя и ключа, hostname `broker-vm-linux`, `write_files`, `runcmd`.
- **MTU и IPv6.** При первом инстансе SSH с офиса зависал на обмене ключами (`expecting SSH2_MSG_KEX_ECDH_REPLY`) — MTU 1500 в этой сети не проходит. В `user_data` добавлена служба `manage-mtu.service`: `mtu 1400` на всех не-loopback интерфейсах и отключение IPv6 **на каждом интерфейсе** (первая версия отключала только `all`/`default`, и `eth0` сохранял IPv6-адрес — исправлено). Проверено: `ip link show eth0` → `mtu 1400`, `/proc/sys/net/ipv6/conf/eth0/disable_ipv6=1`, `ip -6 addr show dev eth0` пуст. **Настройка зашита в `create_server.py`, вручную повторять не нужно.**
- **Время загрузки:** ОС до конца `cloud-init` — около 16 с; `vm_start` из `SHUTOFF` до `ACTIVE + SSH + X` — 29,9 с; пробуждение первым инструментом `screenshot` (вместе со снимком) — 37,0 с; пробуждение вызовом `run` — 31,6 с.
- **Потребление ресурсов:** в простое `free -m` → занято 354 МБ из 3 921 МБ; корневой диск 57 ГБ, занято 1,5 ГБ (3 %). Менеджеров входа нет (`gdm`, `lightdm`, `sddm` — `inactive`, пакетов нет), пакетов графических оболочек нет.
- **Тома Cinder в этом облаке не работают, снапшотов нет** — чистое состояние получается только пересозданием сервера.

## Шаги развёртывания (✅, скриптами)

1. `ensure_access.py` — группа безопасности `linux-vm`, ключевая пара `linux-vm`, порт `broker-vm-linux` в `Internet-18` (IP известен сразу).
2. `create_server.py` — сервер из образа `Debian-13-amd64` на `skyhost.vds-4` с `user_data` (пользователь `tester`, `manage-mtu.service`), запись `~/.config/infra-stand-linux/config.json`.
3. `deploy_guest.sh` — заливка `guest/` по SSH и запуск `install.sh` от root: пакеты, файлы гостя, `sudoers`, SSH только по ключу, linger и X-сессия, таймер авто-выключения.
4. Установка моста из `bridge/` в `~/.local/share/infra-stand-linux/bridge/` и `npm ci` в этом каталоге.

Проверка полного пересоздания стенда с нуля этими скриптами **не выполнялась** (📄): первое развёртывание шло ими же, с одним пересозданием после обнаружения проблемы MTU. Запуск скриптов из копии в скилле тоже не выполнялся (📄) — копия сверена с исходниками по sha256 (см. `scripts/README.md`).

## Состав пакетов (✅, `install.sh`)

`xvfb openbox xdotool maim imagemagick wmctrl xclip x11-utils x11-xserver-utils xprintidle dbus-x11 at-spi2-core libgl1-mesa-dri mesa-utils fonts-dejavu-core fonts-liberation xfonts-base xterm zenity`.

- **`xfonts-base` обязателен** (добавлен по ходу): без него `xterm` ругается на отсутствующий шрифт `-misc-fixed-...`.
- Тестовые приложения для приёмки — `xterm` (X11) и `zenity` (GTK).

## Графическая сессия (✅)

- Служба пользователя `manage-linux-session.service` (linger включён), скрипт `/usr/local/bin/manage-linux-session.sh`: `Xvfb :99 -screen 0 1280x800x24 -nolisten tcp`, затем `openbox`.
- **Порядок запуска важен:** `openbox` стартует сразу после готовности X (цикл ожидания `timeout 1 xdpyinfo`); до старта `openbox` счётчик простоя X-сессии вёл себя нестабильно. Журнал сессии — `/home/tester/.infra-stand-linux/session.log` (там же `xvfb.log` и `openbox.log`).
- Сессионная шина D-Bus: системная шина пользователя, при её отсутствии скрипт поднимает `dbus-daemon --session`.
- Обёртки: `/usr/local/bin/manage-linux-x` (окружение X-сессии), `/usr/local/bin/manage-linux-run` (активность на время команды).

## Проверка после развёртывания (✅)

| Что | Чем | Ожидание |
|---|---|---|
| ОС | `linux_run "cat /etc/os-release"` | `PRETTY_NAME="Debian GNU/Linux 13 (trixie)"` |
| Лёгкость | `linux_run "systemctl is-active gdm lightdm sddm"`, `linux_run "free -m"`, `linux_run "df -h /"` | менеджеры входа не активны; занято меньше 1 ГБ; на корневом диске свободно |
| Сеть | `linux_run "ip link show eth0"`, `linux_run "ip -6 addr show dev eth0"` | `mtu 1400`; IPv6-адресов нет |
| Графическая сессия | `linux_screen_info` | `:99`, 1280×800, глубина 24, `wm: Openbox` |
| Приложение | `linux_app {"action":"launch","command":"xterm","wait_for_title":"xterm"}`, затем `linux_screenshot` | окно xterm на снимке |
| Авто-выключение | `linux_run "systemctl is-active manage-linux-idle-shutdown.timer"`, `linux_run "cat /etc/infra-stand-linux/idle-shutdown.json"` | таймер `active`; `idle_minutes: 30` |

Проверка авто-выключения перед сдачей — `references/management.md`.

## Запасные варианты (📚, не проверялись)

Официальный образ Debian `debian-13-genericcloud-amd64.qcow2`; `Xvnc` + VNC вместо `Xvfb`; `agent-desktop` для работы по элементам интерфейса. Признак переключения — в `research/2026-12-19-linux-vm-research.md`. Это не рабочий путь, а «что делать при провале».
