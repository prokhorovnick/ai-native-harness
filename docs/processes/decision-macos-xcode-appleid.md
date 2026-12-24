# Решение designer: Apple ID и Xcode в составе macOS-стенда

Дата: 2026-12-24. Основание: требование пользователя от 2026-12-24 («Apple ID мы должны устанавливать всегда при развёртывании стенда macOS. Xcode обязательно входит в стенд»).

## Решение

1. **Apple ID входит в обязательную настройку каждого macOS-стенда.** При развёртывании и пересоздании стенда `<product>-vm-macos` выполняется вход в Apple ID на самом стенде (System Settings → Apple ID / App Store) и проверка доступа к App Store/Xcode. Сессия Apple ID на стенде остаётся; прежнее правило «Apple ID на стенде не остаётся» отменяется.
2. **Логин и пароль Apple ID хранятся только в хранилище офиса** под ключами `APPLE_ID` и `APPLE_ID_PASSWORD` (механизм `office-secrets`); в репозиторий, чат, задачи и `knowledge.md` значения не попадают. Одноразовый код двухфакторной аутентификации запрашивается у заказчика в момент входа и не сохраняется.
3. **Полный Xcode входит в состав стенда.** На Intel-стенде ставится Xcode 16.4 (16F6, universal); Xcode 26.x не ставится. После установки обязательны: `xcode-select -s /Applications/Xcode.app/Contents/Developer`, принятие лицензии, `xcodebuild -runFirstLaunch`, установка iOS SDK и рантайма симулятора (`xcodebuild -downloadPlatform iOS`).
4. **Критерий приёмки стенда:** `xcodebuild -version` возвращает установленную версию, `xcodebuild -showsdks` содержит `iphonesimulator`, `xcrun simctl list` работает, доступен хотя бы один рантайм iOS и симулятор; вход в Apple ID подтверждён на стенде. Без Apple ID, Xcode и симулятора iOS стенд не считается развёрнутым и не сдаётся.
5. **Границы:** изменение касается инструкций и развёртывания стенда; рабочий офис не меняется. **Выполнение 2026-12-24:** на `aidi-vm-macos` выполнен вход Apple ID через `xcodes` 2.2.1 с 2FA (одноразовый код не сохранялся), установлен Xcode 16.4 (16F6) с SDK `iphoneos18.5`/`iphonesimulator18.5`, принята лицензия и выполнен `xcodebuild -runFirstLaunch`; скачан рантайм `iOS 18.6 (22G86)`. Дополнительно исправлена блокировка экрана при автологине (`autoLoginUserScreenLocked=false`). Доказательство — `state/macos-xcode.json`. Оговорка: вход выполнен через Apple ID в `xcodes`, а не через GUI System Settings; для GUI-входа на этом стенде не было рабочего VNC-кадра (TCC Screen Recording). **Симулятор iOS:** первая загрузка заняла ~100 мин (Apple logo до ~99%, процесс не прерывали); после загрузки iPhone 16 Plus (iOS 18.6) мобильный Safari проверил `/` и `/system/` (`state/ios-safari.json` + PNG), Rust-бинарник `x86_64-apple-ios` запущен через `simctl spawn` → HTTP 200 OK. Инструкции дополнены правилом «первую загрузку не прерывать».

## Изменяемые инструкции

- `skills/infra/infra-stand-macos/SKILL.md` — обязательный состав и правила.
- `skills/infra/infra-stand-macos/references/from-scratch.md` — раздел Xcode и Apple ID.
- `skills/infra/infra-stand-macos/references/management.md` — постустановка.
- `skills/infra/infra-stand-macos/references/operate.md` — правила приёмки.
- `skills/infra/infra-stand-macos/references/runbooks/deploy.md` — шаг установки Apple ID и Xcode.
- `skills/design/design-enterprise/SKILL.md` — состав macOS-стенда.
- `docs/processes/assumptions.md` — решение пользователя 2026-12-24.

## Проверка

- `check_skills.py` — дерево скиллов и бюджеты соблюдены.
- `check_harness.py`, `build_docs.py --check` — без ошибок.
- Фактическая установка Xcode на `aidi-vm-macos` проверяется после получения Apple ID; до этого в отчёте фиксируется блокер, а не выполненный пункт.
