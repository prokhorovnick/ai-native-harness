# Развёртывание и пересоздание стенда `<product>-vm-linux`

Скрипты лежат в `scripts/`; назначение каждого файла и порядок применения — `scripts/README.md`. Пошаговый ранбук — `references/runbooks/deploy.md`.

## Что получится

Сервер `<product>-vm-linux` в облаке: образ, флейвор, сеть, группа безопасности и ключевая пара из профиля стенда; пользователь `tester` (SSH только по ключу, `sudo` без пароля); X-сессия `Xvfb :99 1280x800x24` + `openbox`; сторожевой таймер авто-выключения. Метаданные сервера: `managed_by=infra-stand-linux`, `kind=standard`.

## Факты о платформе и образе

- **Администратор образа по умолчанию** определяется настройкой `system_info.default_user` в `/etc/cloud/cloud.cfg` образа. При `user_data` с явным списком пользователей эта учётная запись не создаётся: в системе есть только `tester` и `root` с заблокированным паролем.
- **`cloud-init` обрабатывает `user_data`**: создание пользователя и ключа, имя хоста, `write_files`, `runcmd`. Состояние — `done`.
- **MTU и IPv6.** В этой сети MTU 1500 не проходит: SSH с офиса зависает на обмене ключами. В `user_data` добавлена служба `manage-mtu.service`: `mtu 1400` на всех не-loopback интерфейсах и отключение IPv6 **на каждом интерфейсе**. Настройка зашита в `create_server.py`, вручную повторять не нужно.
- **Тома и снапшоты в этом облаке не работают**: чистое состояние получается только пересозданием сервера.

## Шаги развёртывания

1. `ensure_access.py` — группа безопасности, ключевая пара, порт стенда в сети (IP известен сразу).
2. `create_server.py` — сервер из образа с `user_data` (пользователь `tester`, `manage-mtu.service`), запись `~/.config/manage-linux/config.json`.
3. `deploy_guest.sh` — заливка `guest/` по SSH и запуск `install.sh` от root: пакеты, файлы гостя, `sudoers`, SSH только по ключу, linger и X-сессия, таймер авто-выключения.
4. Установка моста из `bridge/` в `~/.local/share/manage-linux/bridge/` и `npm ci` в этом каталоге.

Полное пересоздание стенда с нуля этими скриптами проверяется отдельным поручением; результат фиксируется в отчёте.

## Состав пакетов

`xvfb openbox xdotool maim imagemagick wmctrl xclip x11-utils x11-xserver-utils xprintidle dbus-x11 at-spi2-core libgl1-mesa-dri mesa-utils fonts-dejavu-core fonts-liberation xfonts-base xterm zenity`.

- **`xfonts-base` обязателен**: без него `xterm` ругается на отсутствующий шрифт.
- Тестовые приложения для приёмки — `xterm` (X11) и `zenity` (GTK).

## Графическая сессия

- Служба пользователя `manage-linux-session.service` (linger включён), скрипт `/usr/local/bin/manage-linux-session.sh`: `Xvfb :99 -screen 0 1280x800x24 -nolisten tcp`, затем `openbox`.
- **Порядок запуска важен:** `openbox` стартует сразу после готовности X (цикл ожидания `xdpyinfo`); до старта `openbox` счётчик простоя X-сессии нестабилен. Журнал сессии — `/home/tester/.manage-linux/session.log`.
- Сессионная шина D-Bus: системная шина пользователя, при её отсутствии скрипт поднимает `dbus-daemon --session`.
- Обёртки: `/usr/local/bin/manage-linux-x` (окружение X-сессии), `/usr/local/bin/manage-linux-run` (активность на время команды).

## Проверка после развёртывания

| Что | Чем | Ожидание |
|---|---|---|
| ОС | `linux_run "cat /etc/os-release"` | дистрибутив и версия из профиля стенда |
| Лёгкость | `linux_run "systemctl is-active gdm lightdm sddm"`, `linux_run "free -m"`, `linux_run "df -h /"` | менеджеры входа не активны; памяти занято мало; на корневом диске свободно |
| Сеть | `linux_run "ip link show eth0"`, `linux_run "ip -6 addr show dev eth0"` | `mtu 1400`; IPv6-адресов нет |
| Графическая сессия | `linux_screen_info` | `:99`, размер и глубина из профиля, оконный менеджер |
| Приложение | `linux_app {"action":"launch","command":"xterm","wait_for_title":"xterm"}`, затем `linux_screenshot` | окно xterm на снимке |
| Авто-выключение | `linux_run "systemctl is-active manage-linux-idle-shutdown.timer"`, `linux_run "cat /etc/manage-linux/idle-shutdown.json"` | таймер активен; `idle_minutes: 30` |

Проверка авто-выключения перед сдачей — `references/management.md`.

## Запасные варианты

Официальный облачный образ дистрибутива, `Xvnc` + VNC вместо `Xvfb`, сторонний агент рабочего стола. Это не рабочий путь, а «что делать при провале»: выбор варианта — отдельное решение designer.
