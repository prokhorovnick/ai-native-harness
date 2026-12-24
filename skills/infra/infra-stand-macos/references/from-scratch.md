# Стенд macOS с нуля: полная цепочка

Порядок для нового стенда `<product>-vm-macos`: скачивание → сборка образа и настройка OpenCore → установка macOS → постустановка → Xcode. Подробности шагов — `deploy.md`, `console.md`, `management.md`, `known-issues.md`; здесь сквозной порядок и факты, которых в них нет.

Обозначения статуса: ✅ — проверено на офисном стенде; 📄 — факт прогона 2026-12-22 (установка macOS в приватном контуре) или из спецификации, на офисном стенде не проверялось; 📚 — из внешних источников.

## 1. Скачивание и сборка образа ✅ (`deploy.md` §2)

- Recovery: `python3 fetch-macOS-v2.py --action download -b Mac-7BA5B2D9E42DDD94 -m 00000000000000000`, затем `dmg2img`. Полные SHA-256 — `scripts/builder/dl/sha256.txt`.
- OpenCore 1.0.8 RELEASE, Lilu 1.7.2, VirtualSMC 1.3.8, WhateverGreen 1.7.1, VoodooPS2Controller 2.3.7, MCEReporterDisabler 0.5 — версии и SHA-256 в `deploy.md` §2.
- Сборка образа — `scripts/builder/` (`build_efi.py`, `update_recovery.py`, `update_efi.py`, `patch_opencore_i440.py`); готовый образ загружается в Glance; пакет `admin-skipsetup.pkg` кладётся в корень раздела recovery.

## 2. Предварительная настройка ядра (OpenCore) ✅ + факт прогона 📄

- Патч `OpenCore.efi` под i440fx: замена четырёх констант адреса PIIX4 PMC — `scripts/builder/patch_opencore_i440.py`. Признак успеха: «Timer address … from PMC PIIX4 ACPI», частота TSC около 2095 МГц, ядро XNU загружается ✅.
- Конфигурация `config.plist` — `deploy.md` §2: `Kernel → Add` (Lilu, VirtualSMC, WhateverGreen, VoodooPS2Controller и плагины, MCEReporterDisabler), `Kernel → Quirks`, `NVRAM` (`boot-args=keepsyms=1 -v`, `csr-active-config=0`), `PlatformInfo → Generic` (`iMac19,1`, ROM порта инстанса), `ACPI → Add` (`SSDT-EC.aml`), `UEFI → Quirks` и `Output` ✅.
- **Пикер (`Misc → Boot → PickerMode`)**: `External` (OpenCanopy) синтетический ввод консоли CloudCore не принимает — `click`, `clickat`, `rel+click`, `key Down`, `key Enter` без эффекта 📄. Рабочий вариант — `PickerMode=Builtin` (текстовый пикер): `Down` выбирает «macOS Base System», `Enter` загружает recovery, клавиатура в recovery работает ✔ 📄. Установка начинается с выбора тома в пикере, поэтому образ для установки через консоль собирается с `Builtin`.

## 3. Инстанс и установка macOS ✅ (`deploy.md` §3–4, `console.md`)

1. Флейвор `skyhost.vds-8` (4 vCPU / 8 ГБ / 70 ГБ), сеть, группа безопасности `macos-vm` (22, 2222, 5900, 5901 и ICMP с IP офиса), ключевая пара ✅.
2. Экран и ввод — консоль noVNC: `POST /servers/{id}/action {"os-getVNCConsole": {"type": "novnc"}}`, драйвер `scripts/console/console.mjs` (перед первым запуском `npm ci`) ✅. Эндпоинт `/remote-consoles` отвечает 404 — использовать `os-getVNCConsole` 📄.
3. В recovery: `ifconfig en0 mtu 1400`, затем `diskutil addPartition disk0s2 APFS MACOS 0` ✅.
4. Установка: `"/Install macOS Sequoia.app/Contents/Resources/startosinstall" --agreetolicense --volume /Volumes/MACOS --nointeraction --installpackage /admin-skipsetup.pkg` ✅. После каждого `MACH Reboot` — Nova `reboot HARD` ✅.
5. **Сеть для установщика в приватном контуре** 📄: установщик сам скачивает нагрузку с CDN Apple, а приватные машины выходят в интернет только через прикладной прокси управляющей машины; в recovery нет SystemConfiguration (`preferences.plist` только для чтения, `networksetup` и `scutil` недоступны). На управляющей машине: alias-адрес в подсети стенда с `allowed_address_pairs` порта (иначе port security отбрасывает пакеты), прямой DNS-форвардер, override-хосты Apple (`*.apple.com`, `*.cdn-apple.com`, `*.mzstatic.com`, `*.aaplimg.com`, `*.icloud.com`) на адрес прокси, SNI-форвардер на 443/80 (TLS end-to-end к CDN, без MITM), правила группы безопасности tcp/443 и tcp/80 из подсети стенда. Признак успеха — установщик качает с `swcdn.apple.com`; ошибка «Failed to download required installer asset (com.apple.MobileAsset_MacSoftwareUpdate.plist)» означает, что сеть не починена. Адреса и имена сервисов — в `knowledge.md` проекта, в скилл не зашиваются.
6. Пакет `admin-skipsetup.pkg` создаёт пользователя `tester`, SSH по ключу и firstboot-демон ✅. Остальное — `management.md`: `sshd_config`, Screen Sharing, автологин, имена, время, IPv6, MTU 1400, Command Line Tools, «лёгкость», обои, авто-выключение ✅.

## 4. Xcode

Полный Xcode нужен там, где сборка идёт через `xcodebuild` (проекты Xcode, iOS, симулятор, Instruments, Interface Builder) 📚; `flutter build macos` тоже вызывает `xcodebuild`, которого в Command Line Tools нет 📄 — на стенде не проверялось. Проверено на офисном стенде: Command Line Tools 16.4 ставятся без Apple ID и на них собирается Swift-приложение (`swiftc`) ✅ (`management.md` п. 6). Что десктопной сборке macOS хватает одних CLT — не проверено 📄: пока нет успешной сборки на стенде с одними CLT, считать это доказанным нельзя. Если сборка без полного Xcode не идёт, полный Xcode нужен и для десктопной сборки — тогда путь §4.1 обязателен.

Что нужно для Xcode на Intel-стенде:

- Xcode 16.4 (16F6), universal — рабочая версия на Intel ✅; Xcode 26.x arm64-only, на Intel не запускается ❌.
- iOS SDK 18.5, симулятор `Pilot iPhone 16` (x86_64), рантайм iOS 18.6 ✅.
- Лицензия принята, `xcodebuild -runFirstLaunch` выполнен ✅; после пересоздания стенда или установки другого Xcode — выполнить снова.

### 4.1. Основной путь — независимая установка (другой стенд не нужен)

Xcode ставится на чистый стенд самостоятельно, другой стенд для этого не требуется.

**Решение пользователя от 2026-12-24:** вход в Apple ID и полный Xcode с iOS SDK и рантаймом симулятора обязательны для каждого macOS-стенда; без них стенд не считается развёрнутым. Сессия Apple ID на стенде остаётся (прежнее правило «сессию удалить» отменено).

1. **Войти в Apple ID на стенде** до установки Xcode:
   - Логин и пароль Apple ID — ключи `APPLE_ID` и `APPLE_ID_PASSWORD` в хранилище офиса; значения берутся только механизмом `office-secrets`, не печатаются и не копируются в репозиторий/отчёт.
   - Ключей нет — запросить их приватной карточкой через механизм `office-secrets` и сохранить в постоянное хранилище; без них установка Xcode блокируется.
   - Вход выполняется на стенде (System Settings → Apple ID или App Store) через VNC; при запросе двухфакторной аутентификации одноразовый код запрашивается у заказчика и не сохраняется.
   - Проверка: на стенде выполнен вход в Apple ID, App Store открывается под учётной записью; факт и дата входа записаны в отчёт без значений секретов.
2. Получить дистрибутив Xcode 16.4 (16F6) 📚: официальная загрузка — `Xcode_16.4.xip` с developer.apple.com/downloads либо `xcodes` под вошедшим Apple ID; оба пути требуют Apple ID. Архив Xcode в хранилище офиса отсутствует; при появлении путь записать в `knowledge.md` проекта. Скачивать на стенд: файл большой, в офис большие файлы не класть (диск офиса ограничен) 📄; в приватном контуре — схема доступа из п. 3.5 📄.
3. Установить на стенде — порядок проверен на офисном стенде, на чистом стенде целиком не прогонялся 📄:
   - распаковать архив (`sudo xip -x Xcode_16.4.xip`) и положить в `/Applications/Xcode.app`; владелец `root:wheel`, права 755;
   - `sudo xcode-select -s /Applications/Xcode.app/Contents/Developer`;
   - `sudo xcodebuild -runFirstLaunch`; при необходимости `sudo xcodebuild -license accept`;
   - проверка: `xcodebuild -version` → 16.4 (16F6); `xcodebuild -showsdks` содержит `iphonesimulator`; `xcrun --show-sdk-path`.
4. Рантайм симулятора: `xcodebuild -downloadPlatform iOS` — доступ к CDN Apple; в приватном контуре — схема из п. 3.5 📄. Проверка: `xcrun simctl list runtimes` содержит установленный рантайм iOS, `xcrun simctl list devices` показывает доступный симулятор.
5. Сессия Apple ID на стенде остаётся (решение 2026-12-24); в отчёте фиксируется факт входа и проверка Xcode/симулятора.
6. **Симулятор iOS:** перед первой загрузкой выполнить «лёгкость» (`management.md` §3), дождаться окончания `XprotectService` после установки Xcode/рантайма. Первая загрузка на `<product>-vm-macos` 2026-12-24 заняла ~100 минут (Apple logo до ~99%, затем чёрный экран с логотипом); её **не прерывать**; после загрузки iPhone 16 Plus (iOS 18.6) мобильный Safari открыл `/` и `/system/`, а `xcrun simctl spawn booted` запустил `x86_64-apple-ios`-бинарник (HTTP 200 OK). Подробности — `known-issues.md` §4b.
7. **Проверенный путь на `<product>-vm-macos` (2026-12-24):** CLI `xcodes` 2.2.1 (`xcodes install 16.4 --directory ~/XcodeDownloads --select --experimental-unxip`) запрашивает `Apple ID:` и `Apple ID Password:`, затем одноразовый код 2FA с доверенного устройства; после входа скачивает Xcode и распаковывает `Xcode-16.4.0.app` в `~/XcodeDownloads` (вход и 2FA выполняются без GUI). Затем `mv ~/XcodeDownloads/Xcode-16.4.0.app /Applications/Xcode.app`, `xcode-select -s /Applications/Xcode.app/Contents/Developer`, `xcodebuild -license accept`, `xcodebuild -runFirstLaunch`; проверка: `xcodebuild -version` → 16.4 (16F6), `xcodebuild -showsdks` содержит `iphoneos18.5` и `iphonesimulator18.5`. Рантайм: `xcodebuild -downloadPlatform iOS` (8,86 ГБ, ~11 мин) → `xcrun simctl list runtimes` показывает `iOS 18.6 (22G86)`.

### 4.2. Запасной путь — копирование с офисного стенда (зависит от другого стенда)

Только если независимая установка недоступна. **На чистом стенде, когда другого стенда нет, этот путь не работает: он опирается на Xcode, уже стоящий на офисном стенде `<product>-vm-macos`** (решение Designer v3.5) 📄.

1. На офисном стенде: `sudo rsync -a /Applications/Xcode.app/ /tmp/Xcode.app/` и передать по SSH.
2. На новом стенде положить в `/Applications/Xcode.app` (`root:wheel`, 755), дальше — шаги 2–4 п. 4.1.

## 5. Чего нет в репозитории

Пакет `admin-skipsetup.pkg`, образ стенда, `kcpassword`, хеш пароля и `authorized_keys` не публикуются (`deploy.md` §5). Исходники: `scripts/builder/`, `scripts/console/`, `scripts/bridge/`, `scripts/pkg/`.
