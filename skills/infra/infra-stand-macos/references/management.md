# Управление, постустановка и авто-выключение

Обозначения статуса: ✅ — проверено на этой платформе (отчёты 04–20); 📄 — взято из спецификации, не проверялось; 📚 — взято из внешних источников, не проверялось.

Состояние после A8–A9 (2026-12-19): стенд `<product>-vm-macos` развёрнут. SSH по ключу и Screen Sharing (VNC) работают; MCP-мост `macos` проверен по 14 операциям (удаление файла в `files` не проверялось); постустановка, «лёгкость», CLT/Swift и тестовое приложение выполнены; авто-выключение установлено и проверено в сокращённом виде — простой → SHUTOFF при `idle_minutes: 1`; проверки открытого SSH 5 минут, кликов раз в 90 секунд и 5-минутного `yes` не проводились.

## 1. MCP-сервер `macos`

Мост лежит в офисе: `~/.local/share/manage-macos/bridge/` — `server.mjs` (stdio, 14 инструментов), `lib/openstack.mjs`, `lib/ssh.mjs`, `lib/vnc.mjs`, `lib/guard.mjs`; зависимости `@modelcontextprotocol/sdk` 1.32.2, `rfb2` 1.1.0, `pngjs` 7.0.0. Исходники установленного моста лежат в репозитории: `scripts/bridge/` (включая правку `lib/ssh.mjs` с `KexAlgorithms`). Конфигурация — `~/.config/manage-macos/config.json`, секреты — `~/.config/manage-macos/secrets.json` (0600).

### Что проверено на живой macOS ✅

- `vm_status`: `ACTIVE`, `ssh_ready: true`, `vnc_ready: true`, `console_user: "tester"`, `idle_shutdown_minutes: 30`; на выключенной машине — `SHUTOFF`, `ssh_ready: false`, машина не включается.
- `vm_start`: включает машину, ждёт SSH/VNC, при необходимости входит `tester` на консоли; 88,7 с и 90,8 с. Клиентский таймаут для `vm_start`/`vm_stop` — не меньше 300 с: вызов с таймаутом 60 с оборвался и машину не поднял.
- `vm_stop`: `sudo /sbin/shutdown -h now` либо fallback `os-stop`; оба проверенных вызова вернули `status: SHUTOFF, graceful: false` (~14 с).
- `vm_keepalive`: обновляет `/var/tmp/manage-macos/keepalive`.
- `run`: `sw_vers` → macOS 15.8.4 (24H326); `exit 3` → `exit_code: 3`; длительные команды (`sleep …`, `yes > /dev/null`) держат машину включённой через active-файл обёртки `/usr/local/bin/manage-macos-run`.
- `files`: `list`/`mkdir`/`write`/`read`/`search` — проверены; удаление файла не проверялось.
- `upload`/`download`: `Hello.swift` и `Info.plist` — размеры совпали.
- `screenshot` (PNG 1280x800), `click`, `type`, `key`, `scroll`: проверены в TextEdit и Hello.app.
- `app` open/list/quit: System Settings, TextEdit, Hello.

### Обязательные исправления и грабли

- **KexAlgorithms**: без `-o KexAlgorithms=ecdh-sha2-nistp256` SSH-клиент выбирает `mlkem768x25519-sha256` и зависает на `SSH2_MSG_KEX_ECDH_REPLY`; с опцией handshake проходит сразу. Опция добавлена в `lib/ssh.mjs` для `ssh` и `scp`.
- **known_hosts**: после пересоздания стенда старые хешированные записи `ssh-keygen -R` не удаляет — очистить `~/.config/manage-macos/known_hosts`. Если процесс моста держит старую конфигурацию — перезапустить мост.
- **MTU 1400**: после установки macOS MTU 1500; `scp` файлов больше MTU зависает, оставляя 0-байтовые файлы и `sftp-server`-сессии. Выполнить на macOS `sudo ifconfig en0 mtu 1400` и `sudo networksetup -setMTU Ethernet 1400`; проверить `networksetup -getMTU Ethernet`.
- **TCC Screen Sharing**: `kickstart` и `launchctl enable`/`bootstrap` открывают 5900, но VNC-кадр чёрный и ввод не идёт (нет TCC Screen Recording). Один раз переключить Screen Sharing в System Settings → General → Sharing (выключить → включить) мышью через консоль CloudCore — после этого кадр и ввод работают.
- **Осиротевшие сессии**: если `scp`/ssh зависали, проверить `ps -axo pid,ppid,etime,command | grep sftp-server` и завершить осиротевшие `sshd-session`/`sftp-server` — иначе `ESTABLISHED` на 22 считается активностью и мешает авто-выключению.
- **`screensharingd` после простоя**: один раз сервис остановился (порт 5900 закрыт); `sudo launchctl load -w /System/Library/LaunchDaemons/com.apple.screensharing.plist` вернул порт, TCC-разрешение сохранилось.
- 📄 Долгоживущий процесс моста держит VNC-соединение 5900 после первого `screenshot`/`click`, и это тоже активность по разделу 4 — следует из устройства моста, но не измерено.
- `/tmp` офиса может очищаться при перезапуске OpenChamber: результаты и снимки сразу сохранять в репозиторий.

## 2. Постустановка (шаг 3 спецификации) ✅

1. **SSH**: `/etc/ssh/sshd_config.d/100-manage-macos.conf` с `PasswordAuthentication no`, `PubkeyAuthentication yes`, `KbdInteractiveAuthentication no`, `ChallengeResponseAuthentication no`; в `/etc/ssh/sshd_config` — `Include /etc/ssh/sshd_config.d/*.conf`, `PasswordAuthentication no`, `PubkeyAuthentication yes`; `sshd -t`; `sshd -T` → `passwordauthentication no`, `pubkeyauthentication yes`, `kbdinteractiveauthentication no`; sshd перезапущен. Ключ `id_ed25519.pub` в `/Users/tester/.ssh/authorized_keys` (600, `tester:staff`). Проверка: `ssh -i ~/.config/manage-macos/id_ed25519 -o KexAlgorithms=ecdh-sha2-nistp256 tester@<ip> sw_vers` → `15.8.4`, `24H326`.
2. **Screen Sharing**: см. раздел 1; `launchctl print system/com.apple.screensharing` → `state = running`; VNC-ввод проверен (TextEdit, кнопка Hello.app, прокрутка).
3. **Автологин**: `/Library/Preferences/com.apple.loginwindow autoLoginUser = tester`; `/etc/kcpassword` (root:wheel 600, 36 B, XOR-обфускация). Запись из `postinstall` после первой загрузки может отсутствовать — проверить и повторить `sudo defaults write /Library/Preferences/com.apple.loginwindow autoLoginUser -string tester`, перезагрузить, проверить `who` (`tester console`). Обязательно выставить `sudo defaults write /Library/Preferences/com.apple.loginwindow autoLoginUserScreenLocked -bool false`: при `1` после автологина экран остаётся заблокированным (VNC-кадр чёрный, ввод не доходит); проверка `CGSSessionScreenIsLocked` после перезагрузки — не заблокирован.
4. **Имена и время**: `sudo scutil --set ComputerName/HostName/LocalHostName <product>-vm-mac`; `sudo systemsetup -settimezone Europe/Moscow`; `systemsetup -gettimezone` → Europe/Moscow; `getusingnetworktime` → On.
5. **Сеть**: `sudo networksetup -setv6off "Ethernet"`; `networksetup -getinfo "Ethernet"` → `IPv6: Off`; MTU 1400 (см. раздел 1).
6. **Command Line Tools / Swift**: `softwareupdate -l` → `Command Line Tools for Xcode-16.4`; `sudo softwareupdate -i 'Command Line Tools for Xcode-16.4' --verbose`; проверить `xcode-select -p`, `swiftc --version`, `xcrun --show-sdk-path`. Получено: Swift 6.1.2, SDK `/Library/Developer/CommandLineTools/SDKs/MacOSX.sdk`. Первый `swift build` через MCP `run` может зависнуть из-за `XprotectService` после установки CLT — повторить по SSH.
7. **Обои**: `System Settings → Wallpaper → Colors → Black` (GUI, мышью через консоль или VNC). Проверка: процессы `WallpaperVideoExtension` и `VTDecoderXPCService` отсутствуют. Шаг обязателен: динамическая заставка даёт ~220 % CPU и ломает порог авто-выключения (раздел 4.4). Эту «лёгкость» выполнять **до** установки Xcode и запуска симулятора iOS; после установки Xcode/рантайма дождаться окончания `XprotectService`. Первая загрузка симулятора iOS может занимать до ~100 минут — не прерывать её (`known-issues.md` §4b).
8. **Apple ID и Xcode (обязательно, решение пользователя 2026-12-24):** войти в Apple ID на стенде (ключи `APPLE_ID`/`APPLE_ID_PASSWORD` в хранилище офиса, 2FA-код запрашивается у заказчика при входе), установить полный Xcode 16.4 (16F6) с iOS SDK и рантаймом симулятора, принять лицензию и выполнить `xcodebuild -runFirstLaunch` — порядок и проверки в `references/from-scratch.md`, раздел 4. Сессия Apple ID остаётся. Без Apple ID, Xcode и симулятора iOS стенд не сдаётся.

## 3. «Лёгкость» (раздел 6 спецификации) ✅

- `pmset -a sleep 0 displaysleep 0 disksleep 0` → `sleep 0`, `displaysleep 0`, `disksleep 0`;
- `sudo mdutil -i off /` → `/ : Indexing disabled.`;
- автообновления: `defaults write /Library/Preferences/com.apple.SoftwareUpdate` — `AutomaticCheckEnabled`, `AutomaticDownload`, `CriticalUpdateInstall`, `ConfigDataInstall` = `0`;
- `com.apple.universalaccess reduceMotion/reduceTransparency` = `1` — писать через GUI-сессию: `sudo launchctl asuser 501 /usr/bin/defaults write com.apple.universalaccess …` (из SSH `defaults write` даёт «Could not write domain»);
- CrashReporter: `DiagnosticMessagesHistory.plist AutoSubmit = 0`;
- IPv6 off (раздел 2, п. 5);
- `sudo nvram boot-args="serverperfmode=1 …"` — **недоступен**: `Error setting variable - 'boot-args': (iokit/common) not permitted`; `nvram boot-args` остаётся `keepsyms=1 -v`;
- **блокировка экрана не отключена**: `idleTime = 0` и `askForPassword = 0` записаны, но `sudo sysadminctl -screenLock off` даёт `MKBDeviceSetGracePeriod error -2`; экран блокируется через ~1–40 минут и после разрыва VNC. Разблокировка — вводом значения поля `tester_password` через VNC. Скрипт отключения блокировки в постустановку не добавлять;
- Apple ID и Xcode: см. п. 8; на старом стенде `<product>-vm-macos` Apple ID не настраивался, Xcode 16.4 был установлен. На `<product>-vm-macos` (2026-12-24) установлены CLT и Rust, Apple ID и Xcode ожидают доступы.

## 4. Авто-выключение (раздел 7 спецификации)

### 4.1. Механизм и файлы

- `/Library/LaunchDaemons/com.manage-macos.idle-shutdown.plist` (`RunAtLoad=true`, `StartInterval=60`, лог `/var/log/manage-macos-idle-shutdown.log`; `launchctl bootstrap system`, `enable`);
- `/Library/Application Support/manage-macos/idle-shutdown.json`: `idle_minutes: 30`, `cpu_threshold_percent: 70`, `grace_seconds: 60`;
- `/usr/local/sbin/manage-macos-idle-shutdown.sh` (755, root:wheel): активность — `HIDIdleTime < 60 s`, `ESTABLISHED` на портах 22 и 5900, файлы в `/var/tmp/manage-macos/active/`, свежий keepalive (mtime меньше `idle_minutes`), `loadavg` не ниже порога × числа ядер; при `idle_minutes` простоя — pending и `wall`, через `grace_seconds` — `shutdown -h now`;
- `/usr/local/bin/manage-macos-run` (755) — обёртка active-файлов для `run` с `keepalive=true`;
- `/etc/sudoers.d/infra-stand-macos`: `tester ALL=(root) NOPASSWD: /sbin/shutdown` (440);
- `/var/tmp/manage-macos` и `/var/tmp/manage-macos/active` — 1777 (иначе `vm_keepalive` получает `permission denied`).

### 4.2. Что проверено в A9

Проверки шли с сокращённым конфигом: `idle_minutes: 1`, `grace_seconds: 30` вместо `idle_minutes: 2` по спецификации; итоговый конфиг на машине — 30/70/60.

| Проверка спецификации (раздел 7) | Что сделано в A9 | Статус |
|---|---|---|
| Простой → SHUTOFF за 4–5 минут при `idle_minutes: 2` | Простой 1 минута + 30 секунд ожидания; в логе `no activity for 60s`, `grace elapsed`, `Shutdown NOW!`; Nova увидела `SHUTOFF` | ✅ сокращённо |
| `run "sleep 420"` → ACTIVE | `run` с `yes … sleep 75` и `keepalive: true` (75,6 с) → ACTIVE более 2 минут после завершения | ✅ частично |
| Открытый SSH-сеанс 5 минут → ACTIVE | Не проводилось | 📄 |
| Клики раз в 90 секунд 5 минут → ACTIVE | Не проводилось | 📄 |
| Простой 4 минуты после активности → SHUTOFF | Не проводилось отдельно (машина остановлена через `vm_stop`) | 📄 |
| `yes` 5 минут без keepalive → ACTIVE | Не проводилось (в A9 `yes` шёл внутри `run` с keepalive) | 📄 |
| Вернуть `30`, `vm_start` → ACTIVE | `vm_start` после SHUTOFF: 88,7 с и 90,8 с | ✅ |

### 4.3. Полная проверка по спецификации

Полная проверка не выполнялась. При пересоздании стенда или при первой возможности выполнить пункты спецификации целиком и заменить эту таблицу.

### 4.4. Порог CPU 70 %

- Порог `cpu_threshold_percent` — доля от числа ядер (4 ядра → 2,8 при 70 %).
- 15 % (0,6) на этом стенде неработоспособны: фоновая нагрузка после загрузки — loadavg 1,8–3 (`apfsd`, `tccd`, `sandboxd`, `logd`), сразу после перезагрузок всплески до 16–53; при 15 % машина всегда считается активной и не выключается.
- Главный источник постоянной нагрузки — динамическая видеозаставка macOS 15 (`WallpaperVideoExtension` и `VTDecoderXPCService`, ~220 % CPU, loadavg 6,5–7); смена обоев на Solid Colors → Black снижает loadavg до ~2–3. Это обязательный шаг постустановки (раздел 2, п. 7).
- 70 % выбраны как значение выше обычного фона и ниже пика от `yes`. Порог чувствителен к всплескам: при loadavg ≥ 2,8 машина не выключится, пока всплеск не спадёт. Не возвращать 15 % без отдельного решения.
- Более надёжное решение (📄, не реализовано): вычитать baseline в скрипте или считать нагрузку по процессу, а не по loadavg.

### 4.5. Что повторить при пересоздании

Установить механизм и файлы из 4.1, записать конфиг 30/70/60, выполнить сокращённую проверку (простой → SHUTOFF, `vm_start` после SHUTOFF, активность через `run` с keepalive), а при первой возможности — полный набор проверок спецификации.

## 5. Управление по SSH/VNC и ограничения

- Ввод через консоль CloudCore (PS/2) в установленной macOS не работает (проверялось до A8); мышь работает. Управление — по SSH (ключ) и Screen Sharing/VNC (порт 5900).
- Пароль для входа и разблокировки — значение поля `tester_password` из `~/.config/manage-macos/secrets.json`: вводить через драйвер консоли (`type-secret tester_password`) или мост, само значение не печатать и в репозиторий не записывать.
- Регистрация для `meta`: сервер `macos`, команда `["/usr/local/bin/node", "/home/openchamber/.local/share/manage-macos/bridge/server.mjs"]`, `cwd` — каталог моста, `pool: true`, `timeout.execution: 3600000`.
- Штатное выключение — `vm_stop` (graceful) или `os-stop`; в проверенных вызовах `vm_stop` завершался fallback-ом `os-stop`.
