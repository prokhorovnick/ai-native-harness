# Пилот релизного цикла и CI/CD (2026-12-24)

Статус: пилот выполнен на реальных стендах; iOS-симулятор под пользователем `ci` — зафиксированное инфраструктурное ограничение, платформа исключена из матрицы и не считается проверенной.

## 1. Стенды и сервисы

| Компонент | Где | Факт | Статус |
|---|---|---|---|
| Gitea 28.5.0 | `aidi-ss-01:3000` (93.183.72.184) | SQLite, systemd `gitea.service`; репозиторий `ciadmin/aidi-ci-pilot` (private); org/repo runner-level регистрация; repo variables `RELEASE_PLATFORMS`, secrets `CI_TOKEN`, `VAULT_TOKEN` | ✅ |
| Vault 2.2.3 | `aidi-ss-01:8200` | file storage, systemd `vault.service`, KV v2 `secret/ci/pilot`; политика `ci-pilot` read-only; ограниченный CI-токен; проверка в `guard`: sha256 значения совпадает, значение не печатается | ✅ |
| Диспетчер `ci-wake` | `aidi-ss-01`, `aidi-ci-wake.service` | опрос `/actions/jobs` с пагинацией, `max_active_stands=1`, cooldown 60 с, обработка 409, поднятие `aidi-vm-linux`/`macos`/`windows` | ✅ |
| Раннер `ci-linux` | `aidi-vm-linux` (`aidi-ci-runner.service`, user `ci`) | Rust 1.100.1 `/opt/ci/{rustup,cargo}`, Node v22.24.0, Android SDK/NDK 27.2.12479018, redroid 13 x86_64 | ✅ |
| Раннер `ci-macos` | `aidi-vm-macos` (LaunchDaemon `org.gitea.runner.ci-macos`, user `ci`) | Xcode 16.4, Rust 1.100.1, Node v22.24.0; `~/Library/Developer/CoreSimulator/Devices` скопирован от `tester`; PATH демона через CLT git (`/Library/Developer/CommandLineTools/usr/bin`) | ✅ сборка/smoke macOS; iOS smoke — ограничение |
| Раннер `ci-windows` | `aidi-vm-windows` (task `aidi-ci-runner`, user `ci`, AtStartup) | MinGit `C:\ci\git\cmd`, Node v22.24.0 `C:\ci\node`, Rust/MinGW `C:\ci\{rustup,cargo}`, `C:\mingw64`; `SeBatchLogonRight` для `ci`; ExecutionPolicy LocalMachine Bypass; wrapper `start-runner.cmd` | ✅ |
| Секреты | Vault на `aidi-ss-01` | В репозитории/логах/артефактах значений нет; `VAULT_TOKEN`/`CI_TOKEN` — repo secrets, маскируются | ✅ |

Новых облачных ВМ не создавалось: использованы существующие `aidi-vm-linux/macos/windows` (CloudCore) и `aidi-ss-01` (Serverspace, 630,17 ₽/мес). Стоимость новых ресурсов — 0 ₽. Стенды после работ выключены (`SHUTOFF`), не удалялись.

## 2. Пилотный проект и матрица

- Репозиторий: `ciadmin/aidi-ci-pilot` (Gitea `http://93.183.72.184:3000/ciadmin/aidi-ci-pilot`), приложение `aidi-client` (Rust std HTTP-клиент + unit-тест), workflow `.gitea/workflows/ci.yml` и `release.yml`.
- Матрица `RELEASE_PLATFORMS = ["linux","android","macos","windows"]`; iOS исключён после того, как smoke в симуляторе от `ci` завис (см. §5), и в отчёте не считается проверенным.
- Гейты MR: Conventional Commits, Vault-проверка, `cargo fmt --check`, `clippy -D warnings`, unit-тесты, сборки и smoke платформ матрицы; для Android — сборка x86_64/arm64 и запуск x86_64 в redroid со скриншотом.

## 3. MR #1 и Release v0.1.0

- MR #1 (`feat/pilot-check` → `main`): **merge commit** `5f131345d3514a2b79988f3029517d8390764769` (19:55:04 UTC). Run 8 — **success**: `guard`, `linux`, `android`, `macos`, `windows` success; `ios` skipped. Доказательства: `docs/processes/state/pilot/{mr-1,run-8,run-9,run-9-jobs,runners,tags}.json`.
- Тег `v0.1.0` → `release.yml` run 9 success: `guard`, `linux`, `android`, `macos`, `windows`, `publish` success; `ios` skipped.
- **Gitea Release `v0.1.0`** создан автоматически (`id=1`, `published_at=2026-12-24T21:09:39Z`):
  - активы: `aidi-client-linux-x86_64-v0.1.0-release.tar.gz` (202 613 Б), `aidi-client-android-x86_64-v0.1.0-release.tar.gz` (416 500 Б), `aidi-client-macos-x86_64-v0.1.0-release.tar.gz` (188 890 Б), `aidi-client-windows-x86_64-v0.1.0-release.zip` (472 892 Б), `SHA256SUMS`;
  - release notes сгенерированы скриптом `release-notes.mjs` из Conventional Commits (`Новое`, `Исправления`, `Служебное`), диапазон от корневого коммита `1b3cafd` до `v0.1.0`;
  - найден и исправлен дефект: `SHA256SUMS` загружался дважды; в `publish-release.sh` исправлено, для v0.1.1 дубля нет.
- JSON релиза и тегов: `docs/processes/state/pilot/release-v0.1.0.json`, `tags.json`.

## 4. Hotfix v0.1.1 и откат

- Ветка `hotfix/0.1.1` от `v0.1.0`: коммит `09f3672` (`fix: обновить User-Agent клиента до 0.2`) + `494b0a8` (`fix(ci): не дублировать SHA256SUMS при публикации релиза`).
- MR #2 (`hotfix/0.1.1` → `main`): run 11 success (`guard`, `linux`, `android`, `macos`, `windows`; `ios` skipped), **merge commit** `6486a31e69fc59f0b55c2dbe9061aa734534d3ba`.
- Тег `v0.1.1` → `release.yml` run 12: `guard`, `linux`, `android`, `macos`, `windows`, `publish` — success; `ios` skipped. **Gitea Release `v0.1.1`** создан автоматически (`id=2`, `published_at=2026-12-24T21:48:13Z`): активы `aidi-client-{linux,android,macos,windows}-x86_64-v0.1.1-release` (4 архива) + один `SHA256SUMS` (453 Б), release notes из Conventional Commits (`Исправления`: `494b0a8` — не дублировать SHA256SUMS; `09f3672` — обновить User-Agent клиента до 0.2). Доказательство — `docs/processes/state/pilot/release-v0.1.1.json`.
- **Откат на `v0.1.0`:** теги и релизы не удаляются и не переставляются; откат выполнен как возврат потребителей/релиза к стабильному `v0.1.0` (Release `id=1`) — после публикации `v0.1.1` проверено, что `v0.1.0` Release и все его 6 активов остаются доступны (`docs/processes/state/pilot/release-v0.1.0-rollback-check.json`), `v0.1.1` остаётся в истории. Процедура отката зафиксирована в `developer-release/references/release-cycle.md`.
- **Финал:** все стенды `aidi-vm-*` — `SHUTOFF` (не удалены), `aidi-ss-01` — Active (Gitea/Vault/ci-wake работают).

## 5. Инфраструктурные ограничения пилота

1. **iOS-симулятор от пользователя `ci`:** обе цели собраны (`x86_64-apple-ios`, `aarch64-apple-ios`), но `simctl bootstatus -b` завис на `Waiting on BackBoard` после переноса/первого boot device set для нового пользователя; smoke iOS не завершён, iOS исключён из `RELEASE_PLATFORMS` и не считается проверенным. Ранее проверенный вручную iOS Safari/Rust в симуляторе под `tester` остаётся доказательством среды, но не CI-джобы. Требуется отдельное решение: предварительно инициализированный симулятор/агент или отдельный iOS-трек.
2. **macOS XProtect:** после каждой загрузки macOS ~8–10 минут сканирует Xcode/бинарники; джобы в это время ждут на `Prepare all required actions`, `xcrun`/`xcodebuild`/`python3`-шимы могут зависать. Помогло: CLT git (`/Library/Developer/CommandLineTools/usr/bin/git`) в PATH демона/раннера, отказ от `DEVELOPER_DIR` в env, прямой бинарник CoreSimulator `simctl` вместо `xcrun`, служебные правки через `PlistBuddy`/`sed` (не `python3` на стенде). Это инфраструктурный сбой/задержка, не провал кода.
3. **Диспетчер:** исправлены гонка при 409/202 (не поднимать второй стенд, пока первый стартует), пагинация `/actions/jobs` (>50 заданий), ограничение `max_active_stands=1`; отмечались кратковременные запуски Windows из-за первой версии гонки — исправлено, в финале стенды запускаются по одному.
4. **Windows:** раннеру нужен MinGit (иначе не скачиваются actions), Node для JS-actions, PowerShell в PATH, абсолютный `runner.file`, `SeBatchLogonRight` для `ci`, ExecutionPolicy Bypass; первые сборки медленнее из-за Defender/сканирования.
5. **Android:** redroid после cold boot поднимается `redroid.service`; `adb` видит два алиаса (`emulator-5554`, `localhost:5555`) — в скриптах обязателен `-s <serial>`; время ожидания boot_completed до ~60 с.

## 6. Оптимизация параллельной сборки (v0.1.2)

- **Linux-стенд:** флейвор изменён с `skyhost.vds-2` (2 vCPU/2 ГБ/40 ГБ) на `skyhost.vds-8` (4 vCPU/8 ГБ/70 ГБ; диск вырос до 66 ГБ) через Nova `resize` + `confirmResize`; раннер `ci-linux` — `capacity: 2`.
- **Workflow:** у платформенных джоб удалён `needs: guard`; `guard`, `linux`, `android`, `macos`, `windows` стартуют параллельно, `publish` ждёт все сборки. Введены отдельные `CARGO_TARGET_DIR` на джобу (`/opt/ci/target/{guard,linux,android,macos,ios}`, `C:/ci/target/windows`); глобальный `CARGO_TARGET_DIR` из конфигов раннеров убран, чтобы job env реально применялся.
- **Кэши/ускорение:** `sccache 0.23.0` установлен на Linux/macOS/Windows (`RUSTC_WRAPPER`, `SCCACHE_DIR`); macOS runner `capacity: 2`; Windows Defender исключения `C:\ci`, `C:\ci\git`, `C:\ci\target`, `C:\ci\work`.
- **Диспетчер:** `max_active_stands: 3`; на MR #3 одновременно подняты/активны все три стенда (Linux уже активен, macOS и Windows подняты 22:11 UTC).
- **Замеры (после оптимизаций):**
  - холодный MR run 13: `22:11:08 → 22:21:27` (10 мин 19 с; macOS 8 мин 37 с — XProtect-скан после boot; Windows 1 мин 39 с; Linux/Android/guard 4–6 с);
  - тёплый MR run 14: `22:21:56 → 22:23:38` (**1 мин 42 с**; все платформы стартовали в 22:21:56–57; macOS 11 с, Linux/guard 4 с, Android 6 с, Windows 1 мин 42 с — узкое место);
  - тёплый релиз run 15 (`v0.1.2`): `22:24:09 → 22:25:15` (**1 мин 06 с**; все платформы стартовали параллельно; Windows 60 с, macOS 9 с, publish 4 с).
- **MR #3 / Release v0.1.2:** merge commit `ba13b84b55770464fcaad368c948cc27865982c5`, тег `v0.1.2`, Gitea Release `id=3` (`published_at=2026-12-24T22:25:13Z`): 4 архива linux/android/macos/windows + один `SHA256SUMS`, release notes (`Производительность`: `86f8833`; `Документация`: `1c15b88`). Доказательства — `run-13*.json`, `run-14*.json`, `run-15*.json`, `release-v0.1.2.json`, `optimization.json`.
- **Стоимость:** новых ВМ нет; изменился только флейвор `aidi-vm-linux` на 4 vCPU/8 ГБ (тариф CloudCore API не отдаёт — зафиксировать по счёту/панели); `aidi-ss-01` — 630,17 ₽/мес; все стенды после пилота `SHUTOFF`.

## 7. Завершение: тестовое окружение удалено (2026-12-24, 23:10-23:12 UTC)

По решению пользователя перенос **не выполнялся**, тестовые серверы удалены вместе с данными.

| Ресурс | Провайдер | ID | Действие |
|---|---|---|---|
| `aidi-vm-linux` | CloudCore | `c5f3aa54-05f6-4872-bc03-d579133b9a56` | удалён (после resize до 4 vCPU/8 ГБ) |
| `aidi-vm-macos` | CloudCore | `c58a5826-c7b6-4aa8-a52d-f3333629ee1d` | удалён |
| `aidi-vm-windows` | CloudCore | `86ebab26-2ed7-4c94-8f25-e353e278166c` | удалён |
| `aidi-ss-01` | Serverspace | `l16s1387600` (93.183.72.184, 630,17 ₽/мес) | удалён вместе с Gitea/Vault/`ci-wake`/nginx/PostgreSQL/Redis/приложениями |

Очистка связанных ресурсов (после проверки, что они не использовались другими ВМ):

- CloudCore keypairs: `aidi-key`, `aidi-vm-linux`, `aidi-vm-macos`, `aidi-vm-windows`;
- группы безопасности: `aidi-vm-linux`, `aidi-vm-macos`, `aidi-vm-windows`, `aidi-sg-web` (перед удалением сняты осиротевшие порты `aidi-vm-windows`, `aidi-port-public`, `aidi-port-private`);
- приватная сеть `aidi-net` и осиротевший том `fe6a789d…` (без сервера, статус `error`);
- Serverspace SSH-ключ `aidi-vm-serverspace` (id 59073);
- DNS A-запись `aidi.prokhorovnick.ru → 93.183.72.184` (id 100104365) — удалена; Google DoH и Cloudflare DoH не возвращают A-ответов; TXT-запись SPF домена оставлена.

Итог: активных тестовых ВМ не осталось, новых ресурсов не создано, чужие серверы и `IT office` не тронуты. Локальные файлы секретов/ключей (`~/.config/ai-native-secrets/aidi-*`) оставлены на месте, но токены Gitea/Vault и ключи стендов больше не действительны.

## 8. Ссылки

- Gitea: `http://93.183.72.184:3000/ciadmin/aidi-ci-pilot` (MR #1/#2, runs 8/9/11/12, Releases `v0.1.0`, `v0.1.1`).
- Доказательства: `docs/processes/state/pilot/` (`mr-1.json`, `mr-2.json`, `run-8.json`, `run-9*.json`, `run-11.json`, `run-12*.json`, `release-v0.1.0.json`, `release-v0.1.1.json`, `release-v0.1.0-rollback-check.json`, `runners.json`, `tags.json`, `dispatcher-log.txt`, `ios-limitation.txt`, `optimization.json`, `run-13*.json`, `run-14*.json`, `run-15*.json`, `release-v0.1.2.json`); исходники пилота — в Gitea-репозитории `ciadmin/aidi-ci-pilot` (ветки `feat/pilot-check`, `hotfix/0.1.1`, теги `v0.1.0`, `v0.1.1`).
