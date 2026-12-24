# Решение designer: релизный цикл и CI/CD (2026-12-24)

Статус: **принято пользователем 2026-12-24; оформлено в скиллах/шаблонах; живой пилот на `aidi-*` выполнен 2026-12-24** (см. `pilot-ci-report.md`; iOS-симулятор под `ci` — ограничение, iOS исключён из матрицы).

## 1. Основание

Пользователь утвердил ответы на вопросы по релизному циклу и CI/CD: Gitea Actions на собственных раннерах, trunk-based, SemVer из тега, Gitea Releases, Vault, диспетчер + heartbeat. Детали — `assumptions.md`, раздел 7. Существующий пилот конвейера (MR #1 и релиз `v0.1.0`, 6 джоб) подтвердил работоспособность Gitea Actions, раннеров `ci-*` и диспетчера в предыдущем проекте; новый цикл с тегом как источником версии, Gitea Releases, release notes и smoke-процедурами требует пилотного прогона 📄.

## 2. Целевая схема

| Область | Решение |
|---|---|
| Git/CI | Gitea + Gitea Actions на tools-сервере проекта; GitHub Actions не используется |
| Раннеры | на проектных стендах, режим `host`, пользователь `ci` без `sudo`; метки `ci-linux`, `ci-macos`, `ci-windows`; Windows-раннер только для проектов с Windows в матрице |
| Ветвление | trunk-based, `main` всегда зелёный, feature-ветки через MR, merge commit |
| Коммиты | Conventional Commits, формат проверяется в MR |
| Версия | SemVer из аннотированного тега `vX.Y.Z`; файл `VERSION` не источник истины |
| Триггеры | `pull_request` в `main` → `ci-check`; push тега `v*` → `ci-release` |
| Матрица платформ | итог clarification loop в `knowledge`/notes OpenCode; developer материализует в `vars.RELEASE_PLATFORMS`/workflow; платформы вне матрицы не собираются |
| Ворота MR | Conventional Commits, fmt, clippy, unit, сборки платформ матрицы; для мобильных — iOS Simulator и Android redroid build + smoke |
| Мобильные тесты | на каждом MR и теге: запуск, UI/скриншот, HTTP health; iOS — `ci-macos`, Android — `ci-linux` (redroid x86_64) |
| Desktop | Linux/macOS на `ci-linux`/`ci-macos`; Windows на `ci-windows` только при наличии Windows в матрице |
| Подпись/магазины | только внутренние неподписанные артефакты; App Store/Google Play вне этапа |
| Релиз | автоматический Gitea Release после зелёного `ci-release`: артефакты, `SHA256SUMS`, `manifest.json`, release notes из Conventional Commits |
| Hotfix | `hotfix/x.y.z` от релизного тега → MR в `main` → новый patch-тег `vX.Y.(Z+1)` |
| Откат | возврат к предыдущему стабильному тегу/Release; теги не переписываются |
| Окружения | staging/prod-деплой не входит; только Gitea Releases |
| Секреты | Vault на tools-сервере; в CI — защищённые переменные/краткоживущие токены; в логи/артефакты/репозиторий не попадают |
| Стенды | диспетчер `ci-wake` на tools-сервере будит стенд по очереди Gitea; heartbeat раннера держит стенд во время задания; авто-выключение 30 мин не меняется |
| Лимит ВМ | одновременно активны максимум `aidi-ss-01` + один стенд; существующие чужие ВМ и офис не трогаются |

## 3. Границы и стоимость

- Новых облачных ВМ и DNS-записей не создавалось; для пилота Gitea/Vault/`ci-wake` размещены на существующем `aidi-ss-01` (отступление от отдельного tools-сервера ради лимита «один стенд + `aidi-ss-01`»), раннеры — на существующих стендах `aidi-vm-*`.
- Стоимость: новых расходов нет (0 ₽); `aidi-ss-01` — 630,17 ₽/мес (существующий), стенды `SHUTOFF`. Отдельный tools-сервер и TLS/ограничение портов — при масштабировании.
- Реальные Android/iOS-устройства, подпись, магазины и arm64 redroid не входят в этап; iOS smoke в CI не завершён и честно исключён из матрицы.

## 4. Что реализовано

- Новый скилл `developer-release`: релизный цикл, чек-лист, hotfix/откат, скрипт `scripts/release-notes.mjs`.
- Обновлён `developer-ci`: workflow-шаблоны `templates/ci.yml` и `templates/release.yml`, процедура тестирования `references/platform-tests.md`, версии от тега, матрица платформ из knowledge, Vault, Gitea Releases.
- Обновлены `design-enterprise` и `infra-stand-linux`/`macos`/`windows` под раннеры `ci-*`, Vault, матрицу платформ и условный Windows-раннер.
- Тесты: `tests/test_release_notes.py`; проверки харнесса и скиллов.

## 4a. Решение об оптимизации скорости (2026-12-24, v0.1.2)

Разрешено одновременно поднимать все тестовые стенды; Linux-стенд увеличен до 4 vCPU/8 ГБ (флейвор `skyhost.vds-8`) и получил `capacity: 2`; macOS `capacity: 2`; диспетчер — `max_active_stands=3`; платформенные джобы идут параллельно с `guard`; введены раздельные `CARGO_TARGET_DIR`, `sccache` и Defender-исключения. Замеры: холодный MR 10 мин 19 с (в основном XProtect на macOS), тёплый MR 1 мин 42 с, тёплый релиз v0.1.2 1 мин 06 с. Новых ВМ нет, изменилась стоимость флейвора Linux. Детали — `pilot-ci-report.md`, `state/pilot/optimization.json`.

## 5. Что осталось

1. iOS: решение для CI-симулятора под пользователем `ci` (сейчас smoke зависает на BackBoard; iOS исключён из матрицы и не считается проверенным).
2. Защита ветки `main` и тегов `v*`, защищённые переменные вместо токена в HTTP, TLS/firewall для Gitea/Vault на `aidi-ss-01`.
3. Windows heartbeat-хуки/авто-выключение и отдельный tools-сервер при масштабировании.
