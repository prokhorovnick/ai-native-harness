# Процедура тестирования по платформам

Процедура применяется в MR- и релизном пайплайнах. Проверяется только платформа, включённая в матрицу проекта из `knowledge`/notes. Платформа вне матрицы не собирается и в отчёте указывается как «не запускалась», а не «успешна».

> **Статус окружения:** тестовые стенды и tools-сервер пилота удалены 2026-12-24 после проверки; ниже — проверенная процедура, её нужно развернуть на новых стендах.

Обозначения статуса: ✅ — проверено на пилотном проекте `<тестовый репозиторий>` (Gitea 28.5.0, runner 6.2.1, декабрь 2026); 📄 — правило/процедура, требует проверки; 📚 — внешний источник.

## 1. Общие ворота

- Одна матрица платформ на проект: `platforms: [ios, android, linux, windows, macos]`, архитектуры и виды артефактов.
- Обязательные проверки MR: Conventional Commits всех коммитов MR, `cargo fmt --check`, `clippy` (или аналоги стека), unit-тесты, сборки платформ матрицы, smoke мобильных платформ.
- Тег `vX.Y.Z` запускает тот же набор плюс релизные артефакты, checksums и Gitea Release.
- Джобы платформы, отсутствующей в матрице, не создаются; обязательные статусы ветки перечисляют только включённые платформы.
- Сбой инфраструктуры (раннер не поднялся, стенд недоступен, сеть) отделяется от провала теста и фиксируется в отчёте.

## 2. iOS — раннер `ci-macos`

**Среда:** macOS-стенд с входом в Apple ID, Xcode 16.4 (16F6), iOS SDK 18.5, рантайм iOS 18.6, Rust `x86_64-apple-ios` (симулятор) и `aarch64-apple-ios` (сборка под устройство). Проверенная среда — `<product>-vm-macos` ✅.

**MR и тег:**

1. Собрать `.app` симулятора `x86_64` и arm64-сборку без подписи. На пилоте обе цели (`x86_64-apple-ios`, `aarch64-apple-ios`) собраны ✅; `.app` с `Info.plist`, `manifest.json` и `SHA256SUMS` формируется скриптом.
2. Поднять симулятор **прямым бинарником** CoreSimulator, а не через `xcrun`:
   `/Library/Developer/PrivateFrameworks/CoreSimulator.framework/Versions/A/Resources/bin/simctl boot <UDID>`. Шим `/usr/bin/xcrun` (и `/usr/bin/git`, `/usr/bin/xcodebuild`) на macOS-стенде может зависать на `xcodebuild -license check` / XProtect-скане; реальный `xcodebuild` — `/Applications/Xcode.app/Contents/Developer/usr/bin/xcodebuild`, реальный `git` — там же. В PATH демона раннера ставить `/Applications/Xcode.app/Contents/Developer/usr/bin` перед `/usr/bin`, а `DEVELOPER_DIR` в окружение job не задавать.
3. Для пользователя `ci` нужен готовый device set: скопировать инициализированный `~/Library/Developer/CoreSimulator/Devices` пользователя `tester` в `/Users/ci/Library/Developer/CoreSimulator/Devices` (владелец `ci`). Без этого `CoreSimulatorService` нового пользователя зависает на `updateDefaultDevicesAndPairingsForDeveloperDir`/создании устройств ✅ (обход проверен).
4. Установить/запустить: `simctl install <UDID> <app>`, `simctl launch <UDID> <bundle id>`; smoke: `simctl spawn <UDID> <binary> <host>:<port> /api/health` → HTTP 200, скриншот `simctl io <UDID> screenshot`. `bootstatus -b` на первом boot скопированного устройства может долго ждать BackBoard; для CI надёжнее выбирать уже booted-устройство и проверять `spawn`, не блокируясь на `bootstatus` ✅/📄.
5. Для веб-части — открыть URL в Safari (`simctl openurl`, при таймауте `simctl launch <UDID> com.apple.mobilesafari`) и проверить отрисовку.

**Ограничения и факт пилота:** реальное iOS-устройство, подпись IPA, App Store и arm64-симулятор на Intel-хосте не проверяются; arm64-бинарь на Intel не исполняется (`bad CPU type`). В пилоте iOS-джоба собирала обе цели, но smoke в симуляторе от пользователя `ci` не завершился: `bootstatus` завис на `Waiting on BackBoard` (первый boot/инициализация скопированного устройства); платформа исключена из `RELEASE_PLATFORMS` и не считается проверенной — ограничение зафиксировано в отчёте.

## 3. Android — раннер `ci-linux`

**Среда:** Linux-стенд с Android SDK/NDK, Rust `aarch64-linux-android` (релиз) и `x86_64-linux-android` (redroid), Docker и redroid 13 x86_64 без KVM; для параллельной сборки Linux+Android — 4 vCPU/8 ГБ и `capacity: 2`, отдельные `CARGO_TARGET_DIR` на джобу. Проверено на пилоте v0.1.2: `linux` и `android` стартуют одновременно на одном стенде. Binder и `redroid.service` поднимаются автоматически после загрузки (udev/tmpfiles + oneshot systemd). Проверенная среда — `<product>-vm-linux` ✅.

**MR и тег:**

1. Собрать APK/бинарники arm64 (релиз) и x86_64 (redroid); проверить `libc++_shared.so` от того же clang. На пилоте собирались оба бинарника (`aarch64-linux-android`, `x86_64-linux-android`) ✅.
2. Убедиться, что контейнер запущен: `systemctl is-active redroid.service`, `docker ps`; при необходимости `systemctl start redroid.service`. После холодной загрузки стенда binder/udev/tmpfiles + `redroid.service` поднимают redroid автоматически ✅.
3. `adb connect localhost:5555`; выбрать устройство (`adb devices`, взять `emulator-5554`/первое `device`) и далее передавать `-s <serial>`: в redroid одновременно видны `emulator-5554` и `localhost:5555`, без `-s` команда падает `more than one device/emulator` ✅. Проверить `getprop sys.boot_completed` = `1`.
4. `adb install` APK или `adb push` x86_64-бинарника с `chmod 755`; запустить приложение (`am start`) или бинарник с `/api/health` → HTTP 200. На пилоте `<клиент>` x86_64 в redroid вернул HTTP 200 OK ✅.
5. Снимок `adb exec-out screencap -p` (проверка размера > 1 КБ); тап `adb shell input tap` при необходимости. Контейнер после джобы не оставлять работающим на стенде, который не используется; при следующем boot его поднимет `redroid.service`.

**Ограничения:** redroid x86_64 исполняет только x86_64-сборки; arm64-APK, реальное Android-устройство и Google Play в текущем CI не проверяются; KVM отсутствует.

## 4. Linux desktop — раннер `ci-linux`

**Среда:** Linux-стенд с Rust-тулчейном (в пилоте — Slint); для GUI — Xvfb/зависимости по требованию проекта.

1. Сборка `cargo build --release` под `x86_64-unknown-linux-gnu`; упаковка `tar.gz`/deb/AppImage по матрице.
2. Smoke: запуск CLI/приложения (health/вывод, код возврата 0); для GUI — запуск под Xvfb, проверка процесса и окна/скриншота, если проект требует UI-smoke.

**Ограничения:** проверка только на стендовой ОС; подпись пакетов и матрица дистрибутивов вне этапа.

## 5. Windows — раннер `ci-windows` (только если проект требует Windows)

**Среда:** проектный Windows-стенд, отдельный пользователь `ci` без прав администратора, задача планировщика `AtStartup`, тулчейн по матрице (Rust MSVC/MinGW, Node, VS Build Tools — по `infra-stand-windows/references/build-env.md`). На пилоте `<product>-vm-windows` раннер `ci-windows` развёрнут и smoke прошёл ✅: сборка `x86_64-pc-windows-gnu` через MinGW, HTTP 200 OK, артефакт `windows-check` загружен. Особенности установки: нужен MinGit (`<каталог инструментов>\git\cmd` в PATH раннера и job), Node для JS-actions (`<каталог инструментов>\node`, `node_download: false`), PowerShell в PATH (`C:\Windows\System32\WindowsPowerShell\v1.0`), `runner.file` абсолютным путём, `SeBatchLogonRight` пользователю `ci`, `Set-ExecutionPolicy LocalMachine Bypass` (или `shell: cmd` + `-ExecutionPolicy Bypass`), раннер-демон запускается обёрткой `start-runner.cmd` с PATH.

1. Сборка и unit-тесты: `cargo build --release`, `cargo test` (или эквивалент стека). На пилоте `cargo build --release --target x86_64-pc-windows-gnu` ✅.
2. Smoke: запуск CLI/приложения, проверка здоровья/вывода/кода возврата; для GUI — запуск окна и снимок экрана штатным средством Windows; убедиться, что процесс не падает.
3. Артефакт: `.exe`/архив с `manifest.json` и `SHA256SUMS`. На пилоте — `.zip` с `manifest.json`, `SHA256SUMS`, `health.txt`.

**Ограничения:** RDP-вход и Windows-MCP — каналы доступа/ручной проверки, а не замена CI-джобе; подпись, установщик и реальные редакции Windows вне этапа. RDP-тест оставляет консоль разлогиненной, если не восстановить автологин; после RDP-проверки восстанавливать `AutoAdminLogon`/`ForceAutoLogon`/`DefaultPassword` и перезагружать стенд.

## 6. macOS desktop — раннер `ci-macos`

**Среда:** macOS-стенд (Intel x86_64), CLT/Xcode, Rust `x86_64-apple-darwin`; на пилоте `<product>-vm-macos` раннер `ci-macos` прошёл сборку и smoke `<клиент>` (HTTP 200 OK, артефакт `macos-check`) ✅. После каждой загрузки macOS XProtect ~8–10 минут сканирует Xcode/бинарники: джобы, запущенные раньше, ждут на `Prepare all required actions`/`xcodebuild -license check` — это инфраструктурный сбой, не провал теста.

1. Сборка `cargo build --release`; упаковка `.app`/`tar.gz` по матрице.
2. Smoke: запуск CLI/приложения, health/вывод и код возврата; для GUI — запуск и проверка окна/скриншота, если проект требует UI-smoke.

**Ограничения:** подпись/нотаризация, App Store и arm64 desktop отдельно не заявляются без проверки на arm64-хосте; экран хоста может блокироваться (TCC/VNC), поэтому CI-проверка опирается на CLI/процесс и доступный скриншот.

## 7. Что фиксируется в отчёте

| Поле | Содержание |
|---|---|
| Матрица | Платформы, архитектуры, виды артефактов из knowledge |
| Результат по платформе | build / smoke / артефакт / статус (`passed`, `failed`, `not_run`) |
| Инфраструктурный сбой | Где (раннер/стенд/сеть), что перезапущено |
| Ограничения | Что не проверялось (реальные устройства, arm64 redroid, подпись, магазины) |
