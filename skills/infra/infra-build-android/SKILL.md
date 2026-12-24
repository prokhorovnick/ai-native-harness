---
name: infra-build-android
description: "Используй для сборки и проверки Android-приложения на стенде `<product>-vm-linux`: APK, запуск в redroid, снимок экрана, грабли libc++_shared.so."
---

## Когда использовать

- Собрать APK (JDK, SDK, NDK, `cargo-apk2`, цели Rust, фича Slint).
- Запустить и проверить приложение в redroid-контейнере.
- Поднять или остановить redroid-контейнер.
- Разобраться с целями Rust, фичей Slint `backend-android-activity-06`, граблями `libc++_shared.so`.

## Когда не использовать

- Стенд, мост, раннер, «сердцебиение», авто-выключение — `infra-stand-linux`.
- iOS — `infra-build-ios`.
- Конвейер — workflow, триггеры, артефакты, теги версий — `developer-ci`.
- Google Play и релизная подпись — не поддерживается.

## Действия

1. Проверить или поднять стенд — скилл `infra-stand-linux`: диспетчер `ci-wake` поднимает машину под задание сам; вручную `linux_vm_start` — только если диспетчер не сработал.
2. Состав среды — `references/build-env.md`: версии инструментов, цели Rust, фича Slint, команды сборки и redroid, грабли.
3. Сборка APK через `cargo-apk2` 1.6.0; цель под задачу: `aarch64-linux-android` — артефакт релиза, `x86_64-linux-android` — живой запуск в redroid x86_64; фича Slint `backend-android-activity-06`.
4. Живой запуск: redroid 13 x86_64 — `docker run -d --privileged -p 5555:5555 redroid/redroid:13.0.0-latest` (память контейнера 1–2 ГБ); binder-модуль и устройства `/dev/binder`, `/dev/hwbinder`, `/dev/vndbinder` (0666) должны быть загружены/созданы — порядок для нового стенда в `references/build-env.md` §4; `adb connect localhost:5555` → `adb install` (или `adb push` + `adb shell` для нативного Rust-бинарника `x86_64-linux-android`) → запуск.
5. Проверка: тап в приложении — `adb shell input tap`, скриншот — `adb exec-out screencap -p`; для CLI-бинарника — `adb -s emulator-5554 shell /data/local/tmp/aidi-client aidi.prokhorovnick.ru:80 /api/health` (проверено на `aidi-vm-linux`).
6. После проверки остановить контейнер: `docker stop redroid`.
7. Сдавать результат: что сделано, что проверено, что осталось непроверенным — с пометкой статуса.

## Правила

Обозначения статуса сведений:

- ✅ — проверено на стенде;
- 📄 — взято из спецификации или документации, на стенде не проверялось;
- 📚 — из внешних источников;
- ❌ — проверено, не работает.

- Для репо-сборки паковать `libc++_shared.so` от того же clang, которым собран APK; грабли и обход — `references/build-env.md`.
- Заглушка с недостающим символом + `patchelf --add-needed` + переподпись — временный обход на стенде, в репо не тиражировать.
- redroid исполняет APK, собранный под x86_64; исполнение arm64-бинарей контейнером x86_64 не проверено 📄 — не утверждать.
- Docker на стенде — только для redroid-контейнера живого запуска Android ✅; в тулчейн раннера не входит.
- Android-среда поднимается автоматически после холодной перезагрузки: `binder_linux` с `binder,hwbinder,vndbinder`, узлы 0666 через udev/systemd-tmpfiles, `redroid.service` (`docker start redroid`); проверено 2026-12-24 (`state/android-redroid-reboot.json`).
- Не утверждать непроверенное: всё, что помечено 📄 или 📚, так и помечено.

## Ограничения

- Не ставить Android Studio, эмулятор, KVM и GUI-инструменты.
- Не менять конфигурацию раннера и авто-выключение (30/15/60) ради контейнера — это `infra-stand-linux`.
- Контейнер не оставлять работать после проверки: `docker stop redroid`.
- Не печатать секреты стенда.
