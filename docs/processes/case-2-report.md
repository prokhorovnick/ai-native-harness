# Кейс 2: Rust-клиент и сборка по платформам

Дата: 2026-12-24. Запрос: спроектировать клиентское приложение на Rust и собрать его на отдельном стенде Windows, Linux, macOS, iOS, Android.

## Что сделано

- Исходник: `cases/case-2-rust/Cargo.toml`, `cases/case-2-rust/src/main.rs` (только `std`: TCP HTTP/1.1 клиент к `/api/health`).
- **Linux/Ubuntu 24.04** (`aidi-ss-01`, 1 vCPU, 1 ГБ): установлены `rustc 1.75.0`, `cargo 1.75.0`; `cargo build --release` прошёл; `./target/release/aidi-client 127.0.0.1:80 /api/health` вернул 200 и JSON `{"status":"ok","service":"aidi-web","host":"aidi-ss-01",...}` (22:36 UTC).
- Клиент проверен на том же бэкенде кейса 1; сборка воспроизводима командой `cargo build --release` в `/opt/aidi-rust`.
- **macOS 15.8.5 (x86_64, `aidi-vm-macos`):** 2026-12-24 без Apple ID установлены Command Line Tools for Xcode-16.2 (`softwareupdate -i`, `xcode-select -p` → `/Library/Developer/CommandLineTools`, Apple clang 16.0.0) и Rust `rustc/cargo 1.100.1` (rustup, target `x86_64-apple-darwin`). В `/Users/tester/aidi-rust` выполнено `cargo build --release` (12,22 с), получен `Mach-O 64-bit executable x86_64`; `./target/release/aidi-client aidi.prokhorovnick.ru:80 /api/health` вернул `HTTP/1.1 200 OK` и `{"status":"ok","service":"aidi-health-cpp",...}`; доказательство — [`state/macos-rust.json`](state/macos-rust.json). Стенд после сборки выключен (`SHUTOFF`), не удалён.
- **Windows 11 IoT Enterprise LTSC Evaluation (x86_64, `aidi-vm-windows`):** стенд включён на время сборки (08:02–08:13 UTC) и выключен обратно (`SHUTOFF`, не удалён). Установлены rustup и `rustc/cargo 1.100.1` с target `x86_64-pc-windows-gnu`; в качестве линкера установлен переносимый MinGW-w64 16.2.0 posix-seh-ucrt (`C:\mingw64`). В `C:\Users\tester\aidi-rust` выполнено `cargo build --release` (7,51 с), получен `aidi-client.exe` (1 237 833 байта); `aidi-client.exe aidi.prokhorovnick.ru:80 /api/health` вернул 200 OK и `{"status":"ok","service":"aidi-health-cpp",...}`; доказательство — [`state/windows-rust.json`](state/windows-rust.json).

- **Android (aarch64, `aidi-vm-linux`):** на существующем стенде установлены Android SDK (`/opt/android-sdk`: cmdline-tools, platform-tools 37.0.3, platforms;android-35, build-tools 35.0.0) и NDK 27.2.12479018 (r27c), OpenJDK 21; установлен Rust `rustc/cargo 1.100.1` и target `aarch64-linux-android`. В `/root/aidi-rust-android` выполнено `cargo build --release --target aarch64-linux-android` с линкером `aarch64-linux-android24-clang` (1,82 с); получен `ELF 64-bit LSB pie executable, ARM aarch64, dynamically linked, interpreter /system/bin/linker64, for Android 24, built by NDK r27c` (520 408 байт). Это native-бинарник Rust, без Java/APK-обёртки. Доказательство — [`state/android-rust.json`](state/android-rust.json). Стенд после работ выключен (`SHUTOFF`), не удалён.
- **Ограничение запуска Android:** на стенде нет `/dev/kvm`, CPU-флаги `vmx/svm` отсутствуют (`grep -c` → 0), эмулятор Android не установлен, `adb devices` пуст; запуск на Android/эмуляторе/устройстве не проверялся.

## Что не сделано и почему

- **iOS:** на macOS-стенде `rustup target add aarch64-apple-ios` выполнен, но `cargo build --release --target aarch64-apple-ios` линкует с ошибками `xcrun: error: SDK "iphoneos" cannot be located` и `ld: building for 'iOS', but linking in dylib ... built for 'macOS macCatalyst zippered'`: `/Applications/Xcode.app` и рантаймы CoreSimulator отсутствуют, а установка полного Xcode требует Apple ID (внешний блокер). Полученный Mach-O arm64 собран против macOS SDK и не является проверенной iOS-сборкой; на iOS-устройстве/симуляторе не запускался.
- **Android runtime:** сборка под Android выполнена (см. выше), но запуск не проверен: нет KVM/эмулятора/устройства. Для проверки нужен стенд с KVM или физическое Android-устройство; без этого Android подтверждён только по сборке.
- **Итог:** подтверждены сборкой 4 платформы из 5 — Linux/Ubuntu, macOS, Windows и Android (aarch64, build-only); запуск подтверждён на Linux/macOS/Windows. iOS не собран (нет Xcode/iOS SDK и Apple ID), Android-запуск не проверен. Это частичный результат кейса 2, полная матрица не выдаётся за выполненную.

## Стоимость

Работа шла на существующих стендах: `aidi-ss-01` (Serverspace, 630,17 ₽/мес), `aidi-vm-macos` (CloudCore, `skyhost.vds-8`), `aidi-vm-windows` (CloudCore, `skyhost.vds-8`, включён на ~11 минут) и `aidi-vm-linux` (CloudCore `skyhost.vds-2`, включён для кейса 8 и Android-сборки). Новых платных ресурсов не создавалось; macOS, Windows и Linux после работ выключены (`SHUTOFF`).
