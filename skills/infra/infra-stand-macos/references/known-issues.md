# Известные проблемы

**Клавиатурный ввод через консоль CloudCore (PS/2) в установленной macOS не работает (проверялось до A8; в отчёте A8–A9 перепроверка не зафиксирована); причина не установлена. Экран и ввод — через Screen Sharing/VNC (порт 5900) после однократного переключения Screen Sharing в System Settings. SSH и автологин — пакет 1.2 и firstboot-демон.**

Обозначения статуса: ✅ — проверено на этой платформе (отчёты 04–20); 📄 — взято из спецификации, не проверялось; 📚 — взято из внешних источников, не проверялось.

## 1. Что проверено до A8 ✅

- В меню OpenCore клавиатура работает всегда.
- В recovery 15.6.1 **до установки** клавиатура работает: открывается Terminal (`Ctrl+F2` и стрелки), набираются команды. Проверено в двух конфигурациях: все плагины VoodooPS2 и только клавиатура (DEBUG-сборка 2.3.7).
- После установки клавиатура не работает ни в Setup Assistant, ни в том же recovery 15.6.1 — в обеих конфигурациях.
- Мышь при этом работает (с `VoodooPS2Mouse`).
- В подробном журнале загрузки (`-v`) видны `ApplePS2Controller::start entered…` и `initial commandByte = 47`; строка `Timed out on keyboard input stream` в 81 записанном кадре не найдена.
- В recovery 15.6.1 **после установки** (до первого запуска установленной системы) Terminal открывается мышью, но ввод с клавиатуры не отображается: создать пользователя из recovery нельзя.
- В Setup Assistant меню ввода содержит только `U.S.`, `Other Input Sources` и `Remove Current Input Source`; пункта `Show Keyboard Viewer` нет. В `Other Input Sources` — только раскладки (от `ABC` до `Yoruba`), `Keyboard Viewer` и `Emoji & Symbols` отсутствуют.
- Ввод с клавиатуры в Setup Assistant не доходит: набранный текст на экране выбора страны не меняет выделение. Подсказка «Press Command-Option-F5 to view accessibility options» не кликабельна, сочетание недоступно по той же причине.

## 2. Что проверено и не помогло ✅

- Все плагины VoodooPS2 (Input, Keyboard, Mouse, Trackpad).
- Только `VoodooPS2Keyboard` с DEBUG-сборкой VoodooPS2 2.3.7 (SHA-256 бинарников: контроллер `43c96921…`, клавиатура `b23cc5f4…`).
- `ProvideCurrentCpuInfo=true`.
- Сброс NVRAM через OpenCore.
- Холодный старт (полный `os-stop` / `os-start`).
- Обход Setup Assistant без клавиатуры: оба пути недоступны — ввод в Terminal recovery после установки и экранная клавиатура в Setup Assistant.
- Установка с пакетом 1.1 (A4, A5): Setup Assistant пропускается, пользователь создаётся, но `ShadowHashData` и `disabled.plist` не записываются (`Operation not permitted`, `eDSPermissionError`), SSH закрыт, на экране входа пароль ввести нельзя.

Версии, которые в пилоте не подтвердились: конфликт плагинов VoodooPS2 ([bugtracker #965](https://github.com/acidanthera/bugtracker/issues/965)) и сброшенные биты прерываний контроллера ([VoodooPS2 PR #69](https://github.com/acidanthera/VoodooPS2/pull/69)) — с конфигурацией «только клавиатура» результат тот же.

## 3. Состояние после A8–A9 ✅

- Пакет 1.2: `dscl -passwd` задаёт пароль (`ShadowHashData` читается), `launchctl enable system/com.openssh.sshd` и firstboot-демон `/Library/LaunchDaemons/com.manage-macos.firstboot.plist` включают SSH; SSH по ключу отвечает, `sw_vers` → macOS 15.8.4 (24H326). Подробности — `references/deploy.md`.
- Автологин: запись `autoLoginUser` из `postinstall` после первой загрузки может отсутствовать; после `sudo defaults write /Library/Preferences/com.apple.loginwindow autoLoginUser -string tester` и перезагрузки работает (`who`: `tester console`).
- Screen Sharing: `kickstart`/`launchctl` поднимают порт 5900, но без TCC Screen Recording кадр чёрный и ввод не идёт. После переключения Screen Sharing в System Settings → General → Sharing (выключить → включить) VNC-кадр и ввод клавиш и кликов работают.
- Ввод через VNC проверен: TextEdit (набран текст), Hello.app (клик по кнопке), прокрутка. Мышь через консоль CloudCore работает.
- SSH-клиент: очистить `known_hosts` (хешированные записи `ssh-keygen -R` не удаляет) и использовать `-o KexAlgorithms=ecdh-sha2-nistp256` — без этой опции клиент выбирает `mlkem768x25519-sha256` и зависает на `SSH2_MSG_KEX_ECDH_REPLY`.
- Динамическая видеозаставка macOS 15 грузит машину на ~220 % CPU (`WallpaperVideoExtension` + `VTDecoderXPCService`, loadavg 6,5–7); замена обоев на Solid Colors → Black снижает loadavg до ~2–3.
- Авто-выключение: рабочий конфиг `idle_minutes: 30`, `cpu_threshold_percent: 70`, `grace_seconds: 60`; простой → `SHUTOFF` проверен сокращённо (`idle_minutes: 1`, `grace_seconds: 30`). Подробности — `references/management.md`, раздел 4.
- `vm_stop` возвращает `status: SHUTOFF, graceful: false` (fallback на `os-stop`, ~14 с); `run` сразу после `vm_stop` может упасть с таймаутом ожидания `ACTIVE` — выдержать паузу больше 10 с или поднимать через `vm_start` (88–91 с).
- Экран блокируется: `idleTime = 0` и `askForPassword = 0` записаны, но `sysadminctl -screenLock off` даёт `MKBDeviceSetGracePeriod error -2`; блокировка наступает через ~1–40 минут и после разрыва VNC. Разблокировка — вводом значения поля `tester_password` через VNC.

## 4a. После автологина экран заблокирован, VNC-кадр чёрный (✅ 2026-12-24)

**Симптом.** `who` показывает `tester console`, но VNC-кадр чёрный, VNC-ввод не доходит, `CGSSessionScreenIsLocked` = true; `screencapture` от SSH отдаёт только меню/обои.

**Причина.** В `/Library/Preferences/com.apple.loginwindow` стоит `autoLoginUserScreenLocked = 1`; `sysadminctl -screenLock status` при этом сообщает `screenLock delay is immediate`.

**Что делать.** `sudo defaults write /Library/Preferences/com.apple.loginwindow autoLoginUserScreenLocked -bool false`, перезагрузить (на i440fx — Nova `reboot HARD`), проверить `CGSSessionScreenIsLocked` и `screencapture`. Screen Sharing TCC при этом может оставаться не выданным: VNC-кадр чёрный и ввод не идёт, пока Screen Recording не разрешён; не путать с блокировкой экрана.

## 4b. Первая загрузка iOS Simulator очень долгая (~100 минут) — не прерывать (✅ 2026-12-24)

**Симптом.** После установки Xcode 16.4 и рантайма iOS 18.6 (22G86) первый `xcrun simctl boot` / запуск в `Simulator.app` показывает Apple logo с прогресс-баром; прогресс идёт медленно, подолгу стоит около 95–99%, затем прогресс-бар исчезает и остаётся чёрный экран с логотипом Apple. `simctl spawn booted launchctl print system` может работать, `simctl listapps booted` отдаёт список приложений, но `simctl openurl`/`launch` могут завершаться таймаутом, а `simctl io booted screenshot` — оставаться чёрным. На `aidi-vm-macos` первая загрузка заняла ~100 минут (старт ~11:25 UTC, Safari открылся в 13:08 UTC).

**Причина/наблюдения.** Первый сеанс строит окружение симулятора; в процессах долго виден `update_dyld_sim_shared_cache` (в состоянии `U`), `XprotectService` после установки Xcode/рантайма может сканировать 15+ ГБ, `CoreSimulator.log` пишет `Unable to use dyld shared cache…`. Это не повод убивать процесс: после завершения первой загрузки симулятор работает, Safari открывает страницы, `simctl spawn` запускает бинарники.

**Что делать.**
- До установки Xcode/рантайма выполнить «лёгкость» (`management.md` §3), выставить `autoLoginUserScreenLocked=false`.
- После установки Xcode/рантайма дождаться окончания `XprotectService`; затем запустить `Simulator.app`/`xcrun simctl boot <UDID>` и **не прерывать первую загрузку** — ждать до ~100 минут (проверять скриншот/процессы, но не делать `shutdown`/`erase`/`reboot`).
- Не вызывать `simctl openurl/listapps/spawn` массово до готовности SpringBoard; для команд использовать `perl -e 'alarm 30; exec @ARGV' xcrun simctl …` и явный UDID.
- Если после загрузки Safari не открылся сразу: `xcrun simctl launch booted com.apple.mobilesafari` (таймаут допустим — приложение может уже запуститься), затем повторить `xcrun simctl openurl booted http://…`; скриншот проверять через `xcrun simctl io booted screenshot`.
- Повторные запуски симулятора после первого сеанса должны быть быстрее (отдельно не замерялось); при простое macOS экран хоста может заблокироваться, на `simctl`-скриншоты это не влияет.

## 4. Устаревший маркер активности держит стенд включённым (✅)## 4. Устаревший маркер активности держит стенд включённым (✅)

**Симптом.** Стенд не гаснет часами, хотя заданий нет и «сердцебиение» не работает.

**Причина.** Сторож авто-выключения macOS считает активностью любой файл в `/var/tmp/manage-macos/active/`. После убитого запуска там остаётся маркер без процесса — и стенд не выключается.

**Что делать.** Удалить устаревший файл из `/var/tmp/manage-macos/active/`. Конфигурацию авто-выключения менять не нужно.

**Чего не делать.** Не отключать и не ослаблять авто-выключение, не поднимать пороги: это маскирует симптом, а не устраняет его.

## 5. Чего не делали и не перепроверяли

- Клавиатуру через консоль CloudCore после A8 не перепроверяли: в отчёте A8–A9 перепроверка не зафиксирована.
- Причину `Operation not permitted` и `eDSPermissionError` при прямой записи `ShadowHashData` и `disabled.plist` из `postinstall` не устраняли — обошли через `dscl -passwd` и firstboot-демон.
- Полную проверку авто-выключения по спецификации не выполняли — `references/management.md`, раздел 4.
- Пересоздание стенда из образа `macos-opencore-boot-pkg-a8` целиком не выполняли: образ A8 получен из A5 заменой пакета.
- Удаление файла в операции `files` не проверяли; причину `graceful: false` в `vm_stop` не разбирали.
- 📄 «Мост держит VNC-соединение 5900 после первого `screenshot`/`click`» и «`vm_status` открывает SSH-сессии и сам является активностью» — следует из устройства моста, но не измерено.

## 6. Что делать, если стенд не подходит 📚

Из исследования, на этой платформе не проверялось:

- выделенный сервер с KVM (от 14 900 ₽/мес) с QEMU/Proxmox и OSX-KVM: ввод делать через XHCI и эмулированные USB-клавиатуру и указатель, не через PS/2;
- облачный Mac (AWS EC2 Mac, от $15,6 за сутки, минимум 24 часа).

Гипотезы без проверки сюда не записывать.
