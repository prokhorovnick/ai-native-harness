# W6.07 — Linux, Windows, macOS, Android и iOS в CI

Прогон 25 (MR #18, коммит `0fdbc7f6`, `pull_request`): все шесть заданий success. Джобы выполнялись на стендах `ci-linux`, `ci-windows`, `ci-macos`; стенды поднимал диспетчер по одному.

| Джоба | Что выполнено | Доказательство |
|---|---|---|
| guard | Conventional Commits (7 коммитов), `cargo fmt --check`, `cargo clippy --all-targets`, `cargo test` (6 unit-тестов сервера) | `run-25/logs/108-guard.log` |
| linux | сборка, упаковка, smoke: сервер, CLI, `/health`, отрисовка интерфейса в браузере, снимок | `run-25/logs/109-linux.log`, `run-25/screens/25-check-linux-ui.png` |
| windows | то же, браузер Edge | `run-25/logs/110-windows.log`, `run-25/screens/22-check-windows-ui.png` |
| macos | то же, `chrome-headless-shell` в GUI-сессии консольного пользователя | `run-25/logs/111-macos.log`, `run-25/screens/23-check-macos-ui.png` |
| android | два APK: релизный `aarch64` и `x86_64` для контейнера redroid; живой запуск с явным `adb -s emulator-5554`, `uiautomator dump`, снимок | `run-25/logs/112-android.log`, `run-25/screens/26-check-android-screen.png` |
| ios | сборка ядра под `x86_64-apple-ios`, `swiftc`, симулятор под `ci`: boot, install, launch, снимок, проверка текста интерфейса | `run-25/logs/113-ios.log`, `run-25/screens/24-check-ios-screen.png` |

Отчёты заданий (`CI-REPORT`):

- `build-linux`: `health: ok`, `client_exit: 0`, `ui: ok`, `screenshot: dist/linux/ui.png`;
- `build-windows`: `health: ok`, `client_exit: 0`, `ui: ok`, `screenshot: dist\windows\ui.png`;
- `build-macos`: `health: ok`, `client_exit: 0`, `ui: ok`, `screenshot: dist/macos/ui.png`;
- `build-android`: `serial: emulator-5554`, `ui: ok`, `screenshot: dist/android/screen.png`;
- `build-ios`: `udid: BBEC55D2-…`, `ui: ok`, `screenshot: dist/ios/screen.png`.

Манифесты артефактов содержат `signed: false`, `commit` совпадает с коммитом прогона.

Ни одно задание не было пропущено (`skipped`) и не засчитано по интерактивному запуску: все проверки выполнены в CI под пользователем `ci`.

Холодные и тёплые замеры длительности — W6.09.
