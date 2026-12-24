# Среда сборки на стенде `<product>-vm-linux`

Раннер и «сердцебиение» описаны в `infra-stand/references/runner.md`; ниже — тулчейн Linux-стенда, его `runner.envs` и сборка.

Сборка на этом стенде — десктопная и Android; целевые платформы iOS и Windows собираются на своих стендах ✅.

## Тулчейн (✅)

| Компонент | Факт | Статус |
|---|---|---|
| Rust | 1.100.1: `RUSTUP_HOME=<каталог инструментов>/rustup`, `CARGO_HOME=<каталог инструментов>/cargo`, бинари в `<каталог инструментов>/cargo/bin` | ✅ |
| Node.js | v26.15.1, `<каталог инструментов>/node` — нужен раннеру для JS-действий | ✅ |
| git | 2.47.3 системный | ✅ |
| Графика для Slint | apt: `libxkbcommon-x11-dev`, `libxcb-*`, `libfontconfig1-dev`, `libgl1-mesa-dev` (X11/Wayland dev-библиотеки) | ✅ |
| Android | среда сборки и живой запуск: скилл `infra-build-android` (JDK 17, SDK/build-tools 35, NDK 27.3, `cargo-apk2` 1.6.0; APK arm64 — релиз `v0.1.0` ✅); на `<product>-vm-linux` redroid 13 x86_64 и автозапуск `redroid.service` после холодной перезагрузки проверены 2026-12-24 ✅ | ✅ |

## `runner.envs` (✅)

```
PATH=<каталог инструментов>/cargo/bin:<каталог инструментов>/node/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
RUSTUP_HOME=<каталог инструментов>/rustup
CARGO_HOME=<каталог инструментов>/cargo
CARGO_BUILD_JOBS=2
RUSTC_WRAPPER=<каталог инструментов>/bin/sccache
SCCACHE_DIR=<каталог инструментов>/sccache
```

## Параллельная сборка (✅ v0.1.2)

- Флейвор стенда для параллельной сборки Linux+Android — `skyhost.vds-8` (4 vCPU/8 ГБ/70 ГБ), `capacity: 2`; на `<product>-vm-linux` проверено 2026-12-24.
- `CARGO_TARGET_DIR` задаётся на джобу в workflow (`<каталог инструментов>/target/{guard,linux,android}`), а не в `runner.envs`: иначе он перекрывает job env и джобы мешают друг другу.
- Установлен `sccache 0.23.0` (`RUSTC_WRAPPER=<каталог инструментов>/bin/sccache`, `SCCACHE_DIR=<каталог инструментов>/sccache`).

## Сборка и артефакты (✅)

- Скрипты репозитория: `scripts/build-desktop.sh`, `scripts/build-android.sh`. iOS и Windows собираются на стендах macOS и Windows.
- Версия: `build.rs` читает `VERSION` из корня репозитория и падает при расхождении с `version` в `Cargo.toml`; сверка входит в CI.
- Проверочная сборка MR #1: 6 джоб зелёных (meta, linux, windows, macos, android, ios).
- Релиз тега `v0.1.0`: 6 джоб зелёных; на этом стенде собираются артефакты `*-release` для linux (10,6 МБ) и android (50,2 МБ, APK arm64); срок 90 дней.

**Не проверено / не определено (📄):** запуск APK на реальном устройстве (живой запуск APK проверен в redroid-контейнере ✅ — скилл `infra-build-android`); отмена задания через API в Gitea 1.27.3 недоступна; повторные замеры на большом проекте; пороги свободного места и правила чистки кэшей.

## Платформенные проверки готовности

| Что | Статус |
|---|---|
| Пользователь `ci` без `sudo` | ✅ `sudo -l -U ci` |
| Служба systemd с `User=ci` и `Restart=always` | ✅ юнит на месте |
| Авто-выключение не изменено (30/15/60) | ✅ |
| Тулчейн стека Slint установлен, версии сверены (Rust 1.100.1, Node v26.15.1, git 2.47.3) | ✅ |

## Платформенные правила

- Docker на стенде установлен только для redroid-контейнера живого запуска Android ✅ — исключение зафиксировано, без него redroid не работает; менеджеры VM и GUI-инструменты сборки не ставить.