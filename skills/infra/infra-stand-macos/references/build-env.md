# Среда сборки на стенде `<product>-vm-macos`

Раннер и «сердцебиение» описаны в `infra-stand/references/runner.md`; ниже — тулчейн macOS-стенда, его `runner.envs` и сборка.

Сборка на этом стенде — десктопная и iOS; остальные платформы собираются на своих стендах ✅.

## Тулчейн (✅)

| Компонент | Факт | Статус |
|---|---|---|
| Rust | 1.100.1: `RUSTUP_HOME=/opt/ci/rustup`, `CARGO_HOME=/opt/ci/cargo` | ✅ |
| Node.js | v26.15.1, `/opt/ci/node` — нужен раннеру для JS-действий | ✅ |
| git | 2.39.5 (Apple) | ✅ |
| Компилятор | Command Line Tools 16.4 (clang 17); что десктопной сборке macOS хватает одних CLT — не проверено | 📄 |
| Xcode | 16.4 (16F6), SDK iphoneos18.5/iphonesimulator18.5, рантайм iOS 18.6 (22G86) — установлено и проверено на `aidi-vm-macos` 2026-12-24 | ✅ |

### iOS-цель — скилл `infra-build-ios`

Среда сборки и живой запуск iOS — скилл `infra-build-ios`, `skills/infra/infra-build-ios/references/build-env.md`. На этом стенде iOS-джоба конвейера собирает `.app` симулятора (x86_64).

## `runner.envs` (✅)

```
PATH=/opt/ci/cargo/bin:/opt/ci/node/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin
RUSTUP_HOME=/opt/ci/rustup
CARGO_HOME=/opt/ci/cargo
CARGO_TARGET_DIR=/opt/ci/target
```

## Сборка и артефакты (✅)

- Скрипты репозитория: `scripts/build-desktop.sh`, `scripts/build-ios.sh`.
- Релиз тега `v0.1.0`: 6 джоб зелёных; на этом стенде собираются артефакты `*-release` для macos (6,5 МБ) и ios (8,3 МБ, `.app` симулятора x86_64); срок 90 дней. Проверочная сборка MR #1 — артефакты `calc-desktop-macos-v0.1.0-check` и `calc-desktop-ios-v0.1.0-check`.

**Не проверено / не определено (📄):** срабатывание `job_completed` при отмене задания; повторные замеры на большом проекте; пороги свободного места и правила чистки кэшей. Запуск `.app` в симуляторе проверен живым запуском ✅ — скилл `infra-build-ios`.

## Платформенные проверки готовности

| Что | Статус |
|---|---|
| Пользователь `ci` без прав администратора | ✅ `dseditgroup -o checkmember` |
| LaunchDaemon на месте, `UserName=ci`, `RunAtLoad`, `KeepAlive` | ✅ |
| Авто-выключение не изменено (30/70/60) | ✅ |
| Тулчейн стека Slint установлен, версии сверены (Rust 1.100.1, Node v26.15.1, CLT 16.4) | ✅ |