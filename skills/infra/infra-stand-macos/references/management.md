# Управление, постустановка и авто-выключение

## 1. MCP-сервер `macos`

Мост лежит в офисе: `~/.local/share/manage-macos/bridge/` — `server.mjs` (stdio, 14 операций), `lib/openstack.mjs`, `lib/ssh.mjs`, `lib/vnc.mjs`, `lib/guard.mjs`. Исходники установленного моста — `scripts/bridge/`. Конфигурация — `~/.config/manage-macos/config.json`, секреты — `~/.config/manage-macos/secrets.json` (0600).

В проекте пути могут быть привязаны к продукту: `~/.local/share/<продукт>/manage-macos/bridge/` и `~/.config/<продукт>/manage-macos/`. Тогда мост запускается с `MANAGE_MACOS_CONFIG_DIR=<каталог конфигурации>`, а клиент `infra-stand/scripts/stand.py` — с `STAND_BRIDGE_ROOT=~/.local/share/<продукт>` и `STAND_CONFIG_ROOT=~/.config/<продукт>`; имя стенда в профиле — `stand-macos`. Установка: файлы `bridge/` копируются в каталог моста, затем `npm ci --ignore-scripts`.

Операции моста:

- `vm_status`: состояние машины, готовность SSH (`ssh_ready: true` на активной, `ssh_ready: false` на выключенной) и VNC, пользователь консоли, `idle_shutdown_minutes`; на выключенной машине машину не включает.
- `vm_start`: включает машину, ждёт SSH и VNC, при необходимости входит `tester` на консоли. Клиентский таймаут для `vm_start` и `vm_stop` — не меньше нескольких минут.
- `vm_stop`: штатное выключение `sudo /sbin/shutdown -h now` либо принудительное через API облака.
- `vm_keepalive`: обновляет `/var/tmp/manage-macos/keepalive`.
- `run`: команда на машине; длительные команды держат машину включённой через active-файл обёртки `/usr/local/bin/manage-macos-run`.
- `files`: `list`/`mkdir`/`write`/`read`/`search`.
- `upload`/`download`: передача файлов.
- `screenshot`, `click`, `type`, `key`, `scroll`: экран и ввод через VNC.
- `app`: open/list/quit.

### Обязательные настройки и грабли

- **KexAlgorithms**: без `-o KexAlgorithms=ecdh-sha2-nistp256` SSH-клиент выбирает другой алгоритм обмена ключами и зависает. Опция добавлена в `lib/ssh.mjs` для `ssh` и `scp`.
- **known_hosts**: после пересоздания стенда старые хешированные записи `ssh-keygen -R` не удаляет — очистить `~/.config/manage-macos/known_hosts`. Если процесс моста держит старую конфигурацию — перезапустить мост.
- **MTU 1400**: после установки macOS MTU 1500; передача файлов больше MTU зависает, оставляя пустые файлы. Выполнить на macOS `sudo ifconfig en0 mtu 1400` и `sudo networksetup -setMTU Ethernet 1400`; проверить `networksetup -getMTU Ethernet`.
- **TCC Screen Sharing**: запуск службы открывает порт VNC, но без разрешения на запись экрана кадр чёрный и ввод не идёт. Один раз переключить Screen Sharing в настройках системы (выключить и включить) мышью через консоль облака — после этого кадр и ввод работают.
- **Осиротевшие сессии**: если `scp` или `ssh` зависали, проверить процессы `sftp-server` и завершить осиротевшие сессии — иначе установленное соединение считается активностью и мешает авто-выключению.
- **`screensharingd` после простоя**: если порт VNC закрылся, вернуть службу: `sudo launchctl load -w /System/Library/LaunchDaemons/com.apple.screensharing.plist`; разрешение TCC при этом сохраняется.
- `/tmp` офиса может очищаться при перезапуске: результаты и снимки сразу сохранять в репозиторий.

## 2. Постустановка

1. **SSH**: `/etc/ssh/sshd_config.d/100-manage-macos.conf` с `PasswordAuthentication no`, `KbdInteractiveAuthentication no`, `PubkeyAuthentication yes`, `PermitRootLogin no`; в `/etc/ssh/sshd_config` — `Include /etc/ssh/sshd_config.d/*.conf` (есть по умолчанию); `sshd -t`; `sshd -T` → `passwordauthentication no`, `pubkeyauthentication yes`; `launchctl kickstart -k system/com.openssh.sshd`. Без этого файла macOS разрешает вход по паролю. Ключ `id_ed25519.pub` в `/Users/tester/.ssh/authorized_keys` (600, `tester:staff`). Проверка: `ssh -i ~/.config/manage-macos/id_ed25519 -o KexAlgorithms=ecdh-sha2-nistp256 tester@<ip> sw_vers`.
2. **Screen Sharing**: см. раздел 1; `launchctl print system/com.apple.screensharing` → `state = running`; VNC-ввод проверен.
3. **Автологин**: `/Library/Preferences/com.apple.loginwindow autoLoginUser = tester`; `/etc/kcpassword` (root:wheel 600). Запись из `postinstall` после первой загрузки может отсутствовать — проверить и повторить `sudo defaults write /Library/Preferences/com.apple.loginwindow autoLoginUser -string tester`, перезагрузить, проверить `who` (`tester console`). Обязательно выставить `sudo defaults write /Library/Preferences/com.apple.loginwindow autoLoginUserScreenLocked -bool false`.
4. **Имена и время**: `sudo scutil --set ComputerName/HostName/LocalHostName <имя>` (имя ВМ проекта, например `<продукт>-vm-macos`); `sudo systemsetup -settimezone Europe/Moscow`; `systemsetup -gettimezone`; `getusingnetworktime` → `On`. `systemsetup -settimezone` печатает `### Error:-99`, но пояс применяется: проверять по `date` и `/etc/localtime`.
5. **Сеть**: `sudo networksetup -setv6off "<служба>"`; `networksetup -getinfo "<служба>"` → `IPv6: Off`; MTU 1400 (см. раздел 1). Служба называется `VMXNet3 Ethernet` (не `Ethernet`).
6. **Command Line Tools**: `softwareupdate -l`; `sudo softwareupdate -i '<название>' --verbose`; проверить `xcode-select -p`, `swiftc --version`, `xcrun --show-sdk-path`. Первый `swift build` через мост может зависнуть из-за сканирования защиты после установки — повторить по SSH.
7. **Обои**: `System Settings → Wallpaper → Colors → Black` (мышью через VNC: `open "x-apple.systempreferences:com.apple.Wallpaper-Settings.extension"`, прокрутить панель до `Colors`). Проверка: процессы `WallpaperVideoExtension` и `VTDecoderXPCService` отсутствуют (после перезагрузки). Шаг обязателен: динамическая заставка нагружает CPU и ломает порог авто-выключения. «Лёгкость» выполнять **до** установки Xcode и запуска симулятора; после установки Xcode и рантайма дождаться окончания сканирования защиты. Из командной строки обои не переключаются: `osascript` → System Events из SSH-сессии не отвечает (`AppleEvent timed out`).
8. **Xcode и рантайм симулятора (обязательно)**: полный Xcode с iOS SDK, принятая лицензия и `xcodebuild -runFirstLaunch` — порядок и проверки в `references/from-scratch.md`, раздел 4. Системный вход Apple ID на виртуальной машине невозможен (DeviceIdentity, раздел 8 `known-issues.md`); Xcode ставится через CLI `xcodes` с `XCODES_USERNAME`/`XCODES_PASSWORD` и кодом 2FA, который подаётся в стандартный ввод процесса. `xcodebuild -downloadPlatform iOS` требует полного Xcode и входа не запрашивает. CoreSimulator после `runFirstLaunch` лежит в `/Library/Developer/PrivateFrameworks`, а не внутри Xcode.app. Без Xcode и симулятора iOS стенд не сдаётся.

## 3. «Лёгкость»

- `pmset -a sleep 0 displaysleep 0 disksleep 0`;
- `sudo mdutil -i off /`;
- автообновления: `defaults write /Library/Preferences/com.apple.SoftwareUpdate` — `AutomaticCheckEnabled`, `AutomaticDownload`, `CriticalUpdateInstall`, `ConfigDataInstall` = `0`;
- `com.apple.universalaccess reduceMotion/reduceTransparency` = `1` — на этой версии macOS запись из командной строки отклоняется (`Could not write domain com.apple.universalaccess`) даже через `sudo launchctl asuser <uid> /usr/bin/defaults write …`; шаг пропускается, на нагрузку не влияет;
- CrashReporter: `DiagnosticMessagesHistory.plist AutoSubmit = 0`;
- IPv6 off (раздел 2, п. 5);
- режим производительности `sudo nvram boot-args="serverperfmode=1 …"` недоступен: `not permitted`;
- **блокировка экрана не отключается**: `sudo sysadminctl -screenLock off` не срабатывает; экран блокируется через некоторое время и после разрыва VNC. Разблокировка — вводом значения поля `tester_password` через VNC. Скрипт отключения блокировки в постустановку не добавлять.

## 4. Авто-выключение

### 4.1. Механизм и файлы

Исходники — `scripts/guest/`; установка на стенде — `sudo bash install.sh` из распакованного каталога (идемпотентно).

- `/Library/LaunchDaemons/com.manage-macos.idle-shutdown.plist` (`RunAtLoad=true`, `StartInterval=60`, вывод в `/var/log/manage-macos-idle-shutdown.log`; `launchctl bootstrap system`, `enable`);
- `/Library/Application Support/manage-macos/idle-shutdown.json`: `idle_minutes: 30`, `cpu_threshold_percent: 70`, `grace_seconds: 60`, `keepalive_fresh_seconds: 180`;
- `/usr/local/sbin/manage-macos-idle-shutdown.sh` (755, root:wheel). Активность: `HIDIdleTime` меньше минуты, установленные соединения на портах 22 и 5900, файлы в `/var/tmp/manage-macos/active/` с живым PID, свежий keepalive, рабочая нагрузка — суммарный `pcpu` процессов пользователей `ci` и `tester` не ниже порога × числа ядер. Простой считается от времени последней активности (`/var/tmp/manage-macos/last-activity`): живая активность записывает текущее время, свежее касание keepalive — время файла (не момент проверки), поэтому выключение происходит через порог после последнего касания, а не через два порога. Свежий keepalive отменяет уже назначенное выключение. При простое — pending и `wall`, через `grace_seconds` — `shutdown -h now`;
- `/usr/local/bin/manage-macos-run` (755) — обёртка active-файла с PID на время команды (для `run` с `keepalive=true`); осиротевшие файлы удаляет сторож;
- `/etc/sudoers.d/manage-macos`: `tester ALL=(root) NOPASSWD: /sbin/shutdown` (440);
- `/var/tmp/manage-macos` и `/var/tmp/manage-macos/active` — 1777 (иначе `vm_keepalive` получает отказ в правах); `/var/tmp/manage-macos/keepalive` — 0666: его касаются мост (`tester`) и хуки раннера (`ci`).

Поведение скрипта покрыто тестами на фикстурах: `tests/test_idle_shutdown_macos.py` (системные пробы подменяются экспортированными функциями bash).

### 4.2. Проверка

1. Сокращённая проверка: `idle_minutes: 1`, `grace_seconds: 30`; машину не трогать; ожидание — выключение по простою.
2. Активность удерживает машину: `run` с `keepalive: true` на несколько минут.
3. `vm_start` после выключения поднимает машину.
4. Вернуть конфигурацию 30/70/60.
5. Полная проверка по спецификации (простой при пороге 2 минуты, открытый SSH 5 минут, клики раз в 90 секунд, нагрузка CPU, простой после активности) выполняется отдельным поручением; сокращённую проверку называть сокращённой.

### 4.3. Порог CPU

- Порог `cpu_threshold_percent` — доля от числа ядер; измеряется нагрузка рабочих процессов — пользователей `ci` (раннер) и `tester` (сессия агента), а не всей системы.
- Системные демоны (`tccd`, `apfsd`, `sandboxd`, `diagnosticd`) в расчёт не входят. Наблюдение после прогона CI: они держали среднюю загрузку системы 3,5–4,8 при 4 ядрах больше часа, и стенд по старому критерию `loadavg` не выключился бы никогда. Порог не повышен — изменена величина.
- Загруженный симулятор iOS после джобы остаётся под `ci` и потребляет около половины ядра: это ниже порога и не мешает выключению.
- Низкий порог (15 %) на этом стенде неработоспособен: рабочие процессы симулятора и GUI-сессии держат нагрузку выше него, и машина считается активной.
- Главный источник постоянной нагрузки — динамическая видеозаставка macOS; смена обоев на сплошной чёрный цвет снижает нагрузку. Это обязательный шаг постустановки (раздел 2, п. 7).
- Порог чувствителен к всплескам: при высокой нагрузке машина не выключится, пока всплеск не спадёт. Не возвращать низкий порог без отдельного решения.

### 4.4. Что повторить при пересоздании

Установить механизм и файлы из 4.1, записать конфигурацию 30/70/60, выполнить сокращённую проверку, а при первой возможности — полный набор проверок.

## 5. Управление по SSH/VNC и ограничения

- Ввод через консоль облака в установленной macOS не работает; мышь работает. Управление — по SSH (ключ) и Screen Sharing/VNC.
- Пароль для входа и разблокировки — значение поля `tester_password` из `~/.config/manage-macos/secrets.json`: вводить через драйвер консоли (`type-secret tester_password`) или мост, само значение не печатать и в репозиторий не записывать.
- Регистрация для `meta`: сервер `macos`, команда запуска `node` с путём к `server.mjs` в фактическом каталоге установки моста, `cwd` — каталог моста, `pool: true`, таймаут выполнения больше общего дедлайна моста.
- Штатное выключение — `vm_stop`; если штатное выключение не сработало, мост использует принудительное.
