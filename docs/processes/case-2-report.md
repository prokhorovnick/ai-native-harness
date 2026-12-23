# Кейс 2: Rust-клиент и сборка по платформам

Дата: 2026-12-23. Запрос: спроектировать клиентское приложение на Rust и собрать его на отдельном стенде Windows, Linux, macOS, iOS, Android.

## Что сделано

- Исходник: `cases/case-2-rust/Cargo.toml`, `cases/case-2-rust/src/main.rs` (только `std`: TCP HTTP/1.1 клиент к `/api/health`).
- **Linux/Ubuntu 24.04** (`aidi-ss-01`, 1 vCPU, 1 ГБ): установлены `rustc 1.75.0`, `cargo 1.75.0`; `cargo build --release` прошёл; `./target/release/aidi-client 127.0.0.1:80 /api/health` вернул 200 и JSON `{"status":"ok","service":"aidi-web","host":"aidi-ss-01",...}` (22:36 UTC).
- Клиент проверен на том же бэкенде кейса 1; сборка воспроизводима командой `cargo build --release` в `/opt/aidi-rust`.

## Что не сделано и почему

- **Windows:** стенд `aidi-vm-windows` в `SHUTOFF` (не удалён); для сборки Rust под Windows нужна отдельная среда/тулчейн (`x86_64-pc-windows-gnu`/MSVC) и запуск на Windows-стенде. Не выполнялось.
- **macOS/iOS/Android:** macOS-стенд пересоздан и проходит установку с исправленным пакетом; Xcode/симулятор iOS требуют Apple ID (внешний блокер), Android SDK/эмулятор на стендах отсутствует. Не выполнялось.
- Это частичный результат кейса 2; полная матрица платформ не подтверждена. Не выдаётся за выполненную.

## Стоимость

Работа шла на уже существующей `aidi-ss-01` (Serverspace, 630,17 ₽/мес); новых платных ресурсов не создавалось.
