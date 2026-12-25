# Управление, постустановка и авто-выключение

## 1. MCP-сервер `macos`

Мост лежит в офисе: `~/.local/share/manage-macos/bridge/` — `server.mjs` (stdio, 14 операций), `lib/openstack.mjs`, `lib/ssh.mjs`, `lib/vnc.mjs`, `lib/guard.mjs`. Исходники установленного моста — `scripts/bridge/`. Конфигурация — `~/.config/manage-macos/config.json`, секреты — `~/.config/manage-macos/secrets.json` (0600).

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

1. **SSH**: `/etc/ssh/sshd_config.d/100-manage-macos.conf` с `PasswordAuthentication no`, `PubkeyAuthentication yes`; в `/etc/ssh/sshd_config` — `Include /etc/ssh/sshd_config.d/*.conf`; `sshd -t`; `sshd -T` → `passwordauthentication no`, `pubkeyauthentication yes`; sshd перезапущен. Ключ `id_ed25519.pub` в `/Users/tester/.ssh/authorized_keys` (600, `tester:staff`). Проверка: `ssh -i ~/.config/manage-macos/id_ed25519 -o KexAlgorithms=ecdh-sha2-nistp256 tester@<ip> sw_vers`.
2. **Screen Sharing**: см. раздел 1; `launchctl print system/com.apple.screensharing` → `state = running`; VNC-ввод проверен.
3. **Автологин**: `/Library/Preferences/com.apple.loginwindow autoLoginUser = tester`; `/etc/kcpassword` (root:wheel 600). Запись из `postinstall` после первой загрузки может отсутствовать — проверить и повторить `sudo defaults write /Library/Preferences/com.apple.loginwindow autoLoginUser -string tester`, перезагрузить, проверить `who` (`tester console`). Обязательно выставить `sudo defaults write /Library/Preferences/com.apple.loginwindow autoLoginUserScreenLocked -bool false`.
4. **Имена и время**: `sudo scutil --set ComputerName/HostName/LocalHostName <имя>`; `sudo systemsetup -settimezone <часовой пояс>`; `systemsetup -gettimezone`; `getusingnetworktime` → `On`.
5. **Сеть**: `sudo networksetup -setv6off "Ethernet"`; `networksetup -getinfo "Ethernet"` → `IPv6: Off`; MTU 1400 (см. раздел 1).
6. **Command Line Tools**: `softwareupdate -l`; `sudo softwareupdate -i '<название>' --verbose`; проверить `xcode-select -p`, `swiftc --version`, `xcrun --show-sdk-path`. Первый `swift build` через мост может зависнуть из-за сканирования защиты после установки — повторить по SSH.
7. **Обои**: `System Settings → Wallpaper → Colors → Black`. Проверка: процессы `WallpaperVideoExtension` и `VTDecoderXPCService` отсутствуют. Шаг обязателен: динамическая заставка нагружает CPU и ломает порог авто-выключения. «Лёгкость» выполнять **до** установки Xcode и запуска симулятора; после установки Xcode и рантайма дождаться окончания сканирования защиты.
8. **Apple ID и Xcode (обязательно)**: войти в Apple ID на стенде (ключи `APPLE_ID`/`APPLE_ID_PASSWORD` в хранилище офиса, код двухфакторной аутентификации запрашивается у заказчика при входе), установить совместимый полный Xcode с iOS SDK и рантаймом симулятора, принять лицензию и выполнить `xcodebuild -runFirstLaunch` — порядок и проверки в `references/from-scratch.md`, раздел 4. Сессия Apple ID остаётся. Без Apple ID, Xcode и симулятора iOS стенд не сдаётся.

## 3. «Лёгкость»

- `pmset -a sleep 0 displaysleep 0 disksleep 0`;
- `sudo mdutil -i off /`;
- автообновления: `defaults write /Library/Preferences/com.apple.SoftwareUpdate` — `AutomaticCheckEnabled`, `AutomaticDownload`, `CriticalUpdateInstall`, `ConfigDataInstall` = `0`;
- `com.apple.universalaccess reduceMotion/reduceTransparency` = `1` — писать через GUI-сессию: `sudo launchctl asuser <uid> /usr/bin/defaults write com.apple.universalaccess …`;
- CrashReporter: `DiagnosticMessagesHistory.plist AutoSubmit = 0`;
- IPv6 off (раздел 2, п. 5);
- режим производительности `sudo nvram boot-args="serverperfmode=1 …"` недоступен: `not permitted`;
- **блокировка экрана не отключается**: `sudo sysadminctl -screenLock off` не срабатывает; экран блокируется через некоторое время и после разрыва VNC. Разблокировка — вводом значения поля `tester_password` через VNC. Скрипт отключения блокировки в постустановку не добавлять.

## 4. Авто-выключение

### 4.1. Механизм и файлы

- `/Library/LaunchDaemons/com.manage-macos.idle-shutdown.plist` (`RunAtLoad=true`, `StartInterval=60`, лог `/var/log/manage-macos-idle-shutdown.log`; `launchctl bootstrap system`, `enable`);
- `/Library/Application Support/manage-macos/idle-shutdown.json`: `idle_minutes: 30`, `cpu_threshold_percent: 70`, `grace_seconds: 60`;
- `/usr/local/sbin/manage-macos-idle-shutdown.sh` (755, root:wheel): активность — `HIDIdleTime` меньше минуты, установленные соединения на портах 22 и 5900, файлы в `/var/tmp/manage-macos/active/`, свежий keepalive, `loadavg` не ниже порога × числа ядер; при простое — pending и `wall`, через `grace_seconds` — `shutdown -h now`;
- `/usr/local/bin/manage-macos-run` (755) — обёртка active-файлов для `run` с `keepalive=true`;
- `/etc/sudoers.d/infra-stand-macos`: `tester ALL=(root) NOPASSWD: /sbin/shutdown` (440);
- `/var/tmp/manage-macos` и `/var/tmp/manage-macos/active` — 1777 (иначе `vm_keepalive` получает отказ в правах).

### 4.2. Проверка

1. Сокращённая проверка: `idle_minutes: 1`, `grace_seconds: 30`; машину не трогать; ожидание — выключение по простою.
2. Активность удерживает машину: `run` с `keepalive: true` на несколько минут.
3. `vm_start` после выключения поднимает машину.
4. Вернуть конфигурацию 30/70/60.
5. Полная проверка по спецификации (простой при пороге 2 минуты, открытый SSH 5 минут, клики раз в 90 секунд, нагрузка CPU, простой после активности) выполняется отдельным поручением; сокращённую проверку называть сокращённой.

### 4.3. Порог CPU

- Порог `cpu_threshold_percent` — доля от числа ядер.
- Низкий порог (15 %) на этом стенде неработоспособен: фоновая нагрузка после загрузки держится выше него, и машина всегда считается активной.
- Главный источник постоянной нагрузки — динамическая видеозаставка macOS; смена обоев на сплошной чёрный цвет снижает нагрузку. Это обязательный шаг постустановки (раздел 2, п. 7).
- Порог чувствителен к всплескам: при высокой нагрузке машина не выключится, пока всплеск не спадёт. Не возвращать низкий порог без отдельного решения.

### 4.4. Что повторить при пересоздании

Установить механизм и файлы из 4.1, записать конфигурацию 30/70/60, выполнить сокращённую проверку, а при первой возможности — полный набор проверок.

## 5. Управление по SSH/VNC и ограничения

- Ввод через консоль облака в установленной macOS не работает; мышь работает. Управление — по SSH (ключ) и Screen Sharing/VNC.
- Пароль для входа и разблокировки — значение поля `tester_password` из `~/.config/manage-macos/secrets.json`: вводить через драйвер консоли (`type-secret tester_password`) или мост, само значение не печатать и в репозиторий не записывать.
- Регистрация для `meta`: сервер `macos`, команда запуска `node` с путём к `server.mjs` в фактическом каталоге установки моста, `cwd` — каталог моста, `pool: true`, таймаут выполнения больше общего дедлайна моста.
- Штатное выключение — `vm_stop`; если штатное выключение не сработало, мост использует принудительное.
