# Кейс 2: Rust-клиент и сборка по платформам

Дата: 2026-12-24. Запрос: спроектировать клиентское приложение на Rust и собрать его на отдельном стенде Windows, Linux, macOS, iOS, Android.

## Что сделано

- Исходник: `cases/case-2-rust/Cargo.toml`, `cases/case-2-rust/src/main.rs` (только `std`: TCP HTTP/1.1 клиент к `/api/health`).
- **Linux/Ubuntu 24.04** (`aidi-ss-01`, 1 vCPU, 1 ГБ): установлены `rustc 1.75.0`, `cargo 1.75.0`; `cargo build --release` прошёл; `./target/release/aidi-client 127.0.0.1:80 /api/health` вернул 200 и JSON `{"status":"ok","service":"aidi-web","host":"aidi-ss-01",...}` (22:36 UTC).
- Клиент проверен на том же бэкенде кейса 1; сборка воспроизводима командой `cargo build --release` в `/opt/aidi-rust`.
- **macOS 15.8.5 (x86_64, `aidi-vm-macos`):** 2026-12-24 без Apple ID установлены Command Line Tools for Xcode-16.2 (`softwareupdate -i`, `xcode-select -p` → `/Library/Developer/CommandLineTools`, Apple clang 16.0.0) и Rust `rustc/cargo 1.100.1` (rustup, target `x86_64-apple-darwin`). В `/Users/tester/aidi-rust` выполнено `cargo build --release` (12,22 с), получен `Mach-O 64-bit executable x86_64`; `./target/release/aidi-client aidi.prokhorovnick.ru:80 /api/health` вернул `HTTP/1.1 200 OK` и `{"status":"ok","service":"aidi-health-cpp",...}`; доказательство — [`state/macos-rust.json`](state/macos-rust.json). Стенд после сборки выключен (`SHUTOFF`), не удалён.
- **Windows 11 IoT Enterprise LTSC Evaluation (x86_64, `aidi-vm-windows`):** стенд включён на время сборки (08:02–08:13 UTC) и выключен обратно (`SHUTOFF`, не удалён). Установлены rustup и `rustc/cargo 1.100.1` с target `x86_64-pc-windows-gnu`; в качестве линкера установлен переносимый MinGW-w64 16.2.0 posix-seh-ucrt (`C:\mingw64`). В `C:\Users\tester\aidi-rust` выполнено `cargo build --release` (7,51 с), получен `aidi-client.exe` (1 237 833 байта); `aidi-client.exe aidi.prokhorovnick.ru:80 /api/health` вернул 200 OK и `{"status":"ok","service":"aidi-health-cpp",...}`; доказательство — [`state/windows-rust.json`](state/windows-rust.json).

## Что не сделано и почему

- **iOS:** на macOS-стенде `rustup target add aarch64-apple-ios` выполнен, но `cargo build --release --target aarch64-apple-ios` линкует с ошибками `xcrun: error: SDK "iphoneos" cannot be located` и `ld: building for 'iOS', but linking in dylib ... built for 'macOS macCatalyst zippered'`: `/Applications/Xcode.app` и рантаймы CoreSimulator отсутствуют, а установка полного Xcode требует Apple ID (внешний блокер). Полученный Mach-O arm64 собран против macOS SDK и не является проверенной iOS-сборкой; на iOS-устройстве/симуляторе не запускался.
- **Android:** на macOS- и Windows-стендах, а также на `aidi-ss-01` отсутствуют Android SDK/NDK/эмулятор (`adb`, `sdkmanager`, `emulator` не найдены); без Android SDK сборка и запуск Android-клиента не выполнялись. Это внешний/ресурсный блокер, не сбой стендов.
- **Итог:** подтверждены 3 платформы из 5 — Linux/Ubuntu, macOS, Windows. iOS и Android не подтверждены; это частичный результат кейса 2, полная матрица не выдаётся за выполненную.

## Стоимость

Работа шла на существующих стендах: `aidi-ss-01` (Serverspace, 630,17 ₽/мес), `aidi-vm-macos` (CloudCore, `skyhost.vds-8`) и `aidi-vm-windows` (CloudCore, `skyhost.vds-8`, включён на ~11 минут). Новых платных ресурсов не создавалось; macOS и Windows после сборки выключены (`SHUTOFF`).
