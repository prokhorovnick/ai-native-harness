# Среда сборки и живой запуск Android на стенде `<product>-vm-linux`

Android-среда и живой запуск в redroid проверены на стенде и конвейером ✅. Раннер, «сердцебиение» и авто-выключение стенда — скилл `infra-stand-linux`; здесь — только Android-среда.

Обозначения статуса: ✅ — проверено на стенде; 📄 — взято из спецификации или документации, на стенде не проверялось; 📚 — из внешних источников; ❌ — проверено, не работает.

## 1. Инструменты и версии

| Компонент | Факт | Статус |
|---|---|---|
| JDK | Temurin 17.0.21.1, `<каталог инструментов>/jdk` | ✅ |
| SDK | cmdline-tools 1.1.17205650, `<каталог инструментов>/android`; build-tools 35.0.0; platform android-35 | ✅ |
| NDK | 27.3.13750724 | ✅ |
| cargo-apk2 | 1.6.0 | ✅ |
| Docker | на стенде установлен только для redroid-контейнера живого запуска; в тулчейн раннера не входит | ✅ |

## 2. Цели Rust и Slint

- Цели Rust: `aarch64-linux-android` — артефакт релиза; `x86_64-linux-android` — живой запуск в redroid x86_64 ✅.
- Slint: фича `backend-android-activity-06` ✅.

## 3. Сборка APK

- Сборка через `cargo-apk2` 1.6.0; скрипт репозитория — `scripts/build-android.sh` ✅.
- Артефакт релиза `v0.1.0` — APK arm64, 50,2 МБ ✅.
- Правило `libc++_shared.so`: паковать в APK библиотеку от того же clang, которым собран APK (грабли — раздел 5) ✅.

## 4. Живой запуск в redroid

Контейнер вместо эмулятора: redroid 13 x86_64 в Docker, без эмуляции и KVM ✅.

- **Binder и автозапуск после холодной перезагрузки (проверено на `<product>-vm-linux` 2026-12-24):**
  - `/etc/modprobe.d/binder.conf`: `options binder_linux devices="binder,hwbinder,vndbinder"`; `/etc/modules-load.d/binder.conf`: `binder_linux`.
  - `/etc/udev/rules.d/99-binder.rules`: `KERNEL=="binder", MODE="0666"`, `KERNEL=="hwbinder", MODE="0666"`, `KERNEL=="vndbinder", MODE="0666"`; дополнительно `/etc/tmpfiles.d/binder.conf`: `c /dev/binder 0666 root root - 10:262`, `c /dev/hwbinder 0666 root root - 10:263`, `c /dev/vndbinder 0666 root root - 10:264`.
  - `/usr/local/sbin/redroid-start.sh` (755): если контейнер `redroid` есть — `docker start redroid`, иначе `docker run -d --privileged --name redroid -p 5555:5555 --memory=1536m redroid/redroid:13.0.0-latest`.
  - `/etc/systemd/system/redroid.service`: oneshot, `RemainAfterExit=yes`, `After=docker.service systemd-tmpfiles-setup.service`, `Requires=docker.service`, `ExecStartPre` проверяет `/dev/binder|hwbinder|vndbinder`, `ExecStart=/usr/local/sbin/redroid-start.sh`, `ExecStop=/usr/bin/docker stop redroid`; `systemctl enable redroid.service`.
  - Swap: `/swapfile` 2 ГБ + строка `/swapfile none swap sw 0 0` в `/etc/fstab`.
  - Проверка cold reboot без ручных команд: модуль `binder_linux` загружен, `/dev/binder` 0666 10,262, `/dev/hwbinder` 0666 10,263, `/dev/vndbinder` 0666 10,264, `docker`/`redroid.service` active/enabled, `redroid Up`, `adb connect localhost:5555` → `emulator-5554`, `sys.boot_completed=1`, Rust-клиент → HTTP 200 OK (`state/android-redroid-reboot.json`, `state/android-redroid-reboot.png`).
- Запуск контейнера вручную: `docker run -d --privileged --name redroid -p 5555:5555 --memory=1536m redroid/redroid:13.0.0-latest`, память контейнера 1–2 ГБ ✅.
- Подключение и установка: `adb connect localhost:5555` → `adb install <файл>.apk` ✅.
- Запуск приложения: `adb shell am start -n <пакет>/android.app.NativeActivity` ✅.
- Проверка: тап — `adb shell input tap <x> <y>`, скриншот — `adb exec-out screencap -p` ✅.
- После проверки: `docker stop redroid` — контейнер не оставлять работать ✅.

## 5. Грабли `libc++_shared.so`

- Симптом: APK собран и установлен, при запуске приложение падает — загрузчик не находит `libc++_shared.so` или падает по недостающему символу в C++-рантайме ✅.
- Причина: clang линкует libc++ 20 динамически (`libc++_shared.so`); библиотека в APK отсутствует или собрана другим clang ✅.
- Правильный путь (репо-сборка): паковать `libc++_shared.so` от того же clang, которым собран APK ✅.
- Временный обход на стенде: заглушка с недостающим символом + `patchelf --add-needed` + переподпись APK ✅ — разовый обход, в репо не тиражировать.

## 6. Раннер

Android-джоба конвейера идёт на том же раннере `ci-linux:host`; `runner.envs`, «сердцебиение», авто-выключение (30/15/60) — `infra-stand-linux`, `infra-stand-linux/references/build-env.md`. Артефакт APK arm64 50,2 МБ собран и загружен релизом `v0.1.0` ✅.

## 7. Что проверено / не проверено

| Что | Статус |
|---|---|
| Сборка APK arm64 (JDK 17, SDK 35, NDK 27.3, `cargo-apk2` 1.6.0, фича `backend-android-activity-06`) | ✅ конвейер (релиз `v0.1.0`) |
| Сборка APK x86_64 (`x86_64-linux-android`) | ✅ живой запуск |
| Binder: модуль, устройства, udev, автозагрузка | ✅ настроены на стенде |
| Автозапуск Android после холодной перезагрузки: binder/udev/tmpfiles + `redroid.service`, `sys.boot_completed=1`, Rust-клиент HTTP 200 OK без ручных команд | ✅ 2026-12-24 |
| redroid 13 x86_64: запуск контейнера, `adb connect/install/launch`, тап, скриншот, `docker stop` | ✅ живой запуск |
| redroid на `<product>-vm-linux` без KVM: binder `devices=binder,hwbinder,vndbinder`, Rust `x86_64-linux-android` через `adb push/shell` → HTTP 200 OK, Settings-скриншот | ✅ 2026-12-24 |
| Грабли `libc++_shared.so`: симптом, причина, правильный путь | ✅ |
| Временный обход (`patchelf --add-needed`, переподпись) | ✅ работает, в репо не тиражировать |
| Исполнение arm64-бинарей контейнером x86_64 | 📄 не проверено — при нужде отдельная задача на стенд |
| Реальное Android-устройство | 📄 не проверялось |
| Google Play, релизная подпись | вне области скилла (Ограничения) |

## 8. Правила

- Статусы ✅/📄/📚/❌ — как в `SKILL.md`; не утверждать непроверенное.
- APK с недостающей или чужой `libc++_shared.so` не выпускать: в репо-сборке библиотека — от того же clang, которым собран APK.
- Временный обход с `patchelf` и переподписью не переносить в репозиторий.
- Docker на стенде — только для redroid; эмулятор, KVM, Android Studio не ставить.
- Конфигурацию раннера и авто-выключение не менять ради контейнера — `infra-stand-linux`.
- Секреты стенда не печатать и в репозиторий не класть.
