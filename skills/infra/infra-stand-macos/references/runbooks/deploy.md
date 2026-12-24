# Развернуть или пересоздать macOS-стенд

Цель: стенд `<product>-vm-macos` с установленной macOS, пользователем `tester`, SSH по ключу, Screen Sharing и авто-выключением.

Предусловия: решение designer; профиль доступа CloudCore и ключ пароля; образ `macos-opencore-boot-pkg-a8` в Glance (с пакетом 1.2 в корне раздела recovery); IP сервера офиса; ключ SSH стенда.

Входные данные: имя стенда (с префиксом продукта), флейвор, сеть, IP офиса, имя группы безопасности и ключевой пары.

Подробности платформы, пакета 1.2 и грабли — `references/deploy.md`; постустановка и авто-выключение — `references/management.md`; блокер клавиатуры — `references/known-issues.md`; полная цепочка «с нуля» и Xcode — `references/from-scratch.md`. Пересоздание из образа целиком не выполнялось (📄).

### Шаг 1. Проверить образ и доступ

- Предусловие: профиль и ключ пароля доступны.
- Команда: `python3 skills/infra/infra-cloudcore/scripts/cc.py auth`; `python3 skills/infra/infra-cloudcore/scripts/cc.py images`
- Ожидается: доступ есть; образ `macos-opencore-boot-pkg-a8` со статусом `active`.
- Проверка: образ присутствует в списке.
- Если не так: образ отсутствует — собирать на сборщике по `references/from-scratch.md`; доступ не работает — `infra-cloudcore/references/diagnose.md`.
- Повторный запуск: безопасен.

### Шаг 2. Подготовить ключ и группу безопасности

- Предусловие: шаг 1 прошёл; есть публичный ключ стенда.
- Команда: `python3 skills/infra/infra-cloudcore/scripts/cc.py keypair-ensure --name macos-vm --public-key-file ~/.config/manage-macos/id_ed25519.pub`; `python3 skills/infra/infra-cloudcore/scripts/cc.py secgroup-ensure --name macos-vm --rule tcp:22 --rule tcp:2222 --rule tcp:5900 --rule tcp:5901 --rule icmp --cidr <office_ip>/32`
- Ожидается: ключевая пара и группа безопасности созданы.
- Проверка: `cc.py keypairs` и `cc.py secgroups` содержат `macos-vm`.
- Если не так: ошибка API — `infra-cloudcore/references/diagnose.md`.
- Повторный запуск: идемпотентен.

### Шаг 3. Создать сервер

- Предусловие: шаг 2 прошёл; имя начинается с префикса продукта.
- Команда: `python3 skills/infra/infra-cloudcore/scripts/cc.py create --name <product>-vm-macos --flavor <flavor> --image macos-opencore-boot-pkg-a8 --network <network> --keypair macos-vm --secgroup macos-vm --prefix <префикс> --wait 600`
- Ожидается: `id`, `status=ACTIVE`, `ipv4`.
- Проверка: `python3 skills/infra/infra-cloudcore/scripts/cc.py servers --prefix <префикс>` содержит `<product>-vm-macos` со статусом `ACTIVE`.
- Если не так: код 3 — сервер уже есть, дубль не создаётся; `ERROR` — прочитать `fault`.
- Повторный запуск: при существующем сервере выводит его `id`.

### Шаг 4. Открыть консоль

- Предусловие: шаг 3 прошёл.
- Команда: `python3 skills/infra/infra-cloudcore/scripts/cc.py console --id <id> --out <файл>`; в каталоге драйвера `scripts/console/` выполнить `npm ci`; работать драйвером `scripts/console/console.mjs`.
- Ожидается: адрес консоли получен; драйвер подключается.
- Проверка: файл с адресом существует; драйвер отдаёт кадр.
- Если не так: адрес не получен — перечислить проверенные каналы в отчёте.
- Повторный запуск: адрес одноразовый, при повторе получается новый.

### Шаг 5. Подготовить диск в recovery

- Предусловие: шаг 4 прошёл; в пикере выбрана загрузка recovery (образ собран с `PickerMode=Builtin`).
- Команда: в recovery через консоль: `ifconfig en0 mtu 1400`; `diskutil addPartition disk0s2 APFS MACOS 0`
- Ожидается: раздел APFS `MACOS` создан.
- Проверка: `diskutil list` показывает раздел.
- Если не так: клавиатура в пикере `External` не работает (📄) — нужен образ с `Builtin`; сеть без MTU 1400 нестабильна.
- Повторный запуск: команда создания раздела повторно не выполняется, если раздел уже есть.

### Шаг 6. Запустить установку

- Предусловие: шаг 5 прошёл.
- Команда: `"/Install macOS Sequoia.app/Contents/Resources/startosinstall" --agreetolicense --volume /Volumes/MACOS --nointeraction --installpackage /admin-skipsetup.pkg`; после каждого `MACH Reboot` — `python3 skills/infra/infra-cloudcore/scripts/cc.py power --id <id> hard-reboot`.
- Ожидается: установка доходит до первой загрузки системы; Setup Assistant не появляется.
- Проверка: после перезагрузок система загружается в рабочий стол.
- Если не так: установщик не скачивает нагрузку — сеть для установщика не настроена (см. `references/from-scratch.md` п. 3.5); зависание после `MACH Reboot` — жёсткая перезагрузка.
- Повторный запуск: повторный `startosinstall` на тот же том не выполняется — сначала проверить состояние.

### Шаг 7. Проверить первый вход по SSH

- Предусловие: шаг 6 прошёл.
- Команда: очистить `known_hosts` для адреса; `ssh -i ~/.config/manage-macos/id_ed25519 -o KexAlgorithms=ecdh-sha2-nistp256 tester@<ip> sw_vers`; затем `ifconfig en0 mtu 1400` и `networksetup -setMTU Ethernet 1400`.
- Ожидается: версия macOS; SSH по ключу работает.
- Проверка: `sw_vers` возвращает версию.
- Если не так: ключ не подошёл — сверить ключевую пару (шаг 2); обмен ключами зависает — MTU 1500, применить 1400.
- Повторный запуск: безопасен.

### Шаг 8. Включить автологин

- Предусловие: шаг 7 прошёл.
- Команда: `sudo defaults write /Library/Preferences/com.apple.loginwindow autoLoginUser -string tester`; перезагрузка `cc.py power --id <id> hard-reboot`; `who`.
- Ожидается: `tester console` после перезагрузки.
- Проверка: `who` показывает `tester console`.
- Если не так: автологин не записан — повторить `defaults write` и перезагрузить.
- Повторный запуск: безопасен.

### Шаг 9. Включить Screen Sharing

- Предусловие: шаг 8 прошёл.
- Команда: вручную переключить Screen Sharing в System Settings → General → Sharing (мышью через консоль).
- Ожидается: VNC на порту 5900 отвечает.
- Проверка: подключение к `<ip>:5900` устанавливается.
- Если не так: экран через консоль не обновляется (📄) — состояние гостя оценивать по VNC и SSH.
- Повторный запуск: безопасен.

### Шаг 10. Выполнить постустановку

- Предусловие: шаг 9 прошёл.
- Команда: разделы 2–3 `references/management.md`: `sshd_config`, имена, время, IPv6, MTU 1400, Command Line Tools, «лёгкость», обои.
- Ожидается: постустановка выполнена по чек-листу.
- Проверка: чек-лист `references/management.md`.
- Если не так: шаг не выполнен — не сдавать стенд.
- Повторный запуск: безопасен.

### Шаг 11. Настроить Apple ID и установить Xcode

- Предусловие: шаг 10 прошёл; ключи `APPLE_ID` и `APPLE_ID_PASSWORD` есть в хранилище офиса (или запрошены приватной карточкой через `office-secrets`); заказчик готов сообщить одноразовый код 2FA.
- Команда: войти в Apple ID на стенде через VNC (System Settings → Apple ID / App Store); установить полный Xcode 16.4 (16F6) с iOS SDK и рантаймом симулятора по `references/from-scratch.md`, раздел 4; принять лицензию и выполнить `sudo xcodebuild -runFirstLaunch`.
- Ожидается: вход в Apple ID выполнен, Xcode установлен, iOS SDK и рантайм симулятора доступны.
- Проверка: `xcodebuild -version` → 16.4 (16F6); `xcodebuild -showsdks` содержит `iphonesimulator`; `xcrun simctl list runtimes` содержит рантайм iOS; в отчёте зафиксированы факт входа и версии без значений секретов.
- Если не так: нет ключей Apple ID или кода 2FA — стенд не сдаётся, блокер фиксируется в отчёте; ошибка лицензии/первого запуска — повторить `xcodebuild -license accept` и `xcodebuild -runFirstLaunch`.
- Повторный запуск: безопасен; при наличии Xcode и рантайма шаг не переустанавливает их без необходимости.

### Шаг 12. Настроить и проверить авто-выключение

- Предусловие: шаг 10 прошёл.
- Команда: раздел 4 `references/management.md`, конфигурация 30/70/60; сокращённая проверка — `idle_minutes: 1`, `grace_seconds: 30`.
- Ожидается: по простое стенд переходит в SHUTOFF; `vm_start` поднимает его.
- Проверка: сокращённая проверка пройдена; полная проверка не выполнялась (📄).
- Если не так: авто-выключение не настроено или не проверено — стенд не сдаётся.
- Повторный запуск: безопасен.

### Шаг 13. Установить мост и сдать

- Предусловие: шаг 11 прошёл.
- Команда: `mkdir -p ~/.local/share/manage-macos/bridge && cp -r scripts/bridge/. ~/.local/share/manage-macos/bridge/ && cd ~/.local/share/manage-macos/bridge && npm ci`; блок конфигурации MCP-сервера `macos` передать PM для meta; запись стенда в `knowledge.md` через `office-knowledge`; отметка шага плана.
- Ожидается: мост установлен; `vm_status` отвечает; знание обновлено.
- Проверка: `vm_status` → `ACTIVE`; запись найдена.
- Если не так: мост не запускается — вывод `node server.mjs`; регистрацию выполняет только meta. В блоке для meta путь к `server.mjs` сверить с каталогом установки: `references/management.md` §5 называет исторический каталог `infra-stand-macos`.
- Повторный запуск: безопасен.

Критерий готовности: macOS установлена, SSH и VNC работают, вход в Apple ID выполнен, Xcode 16.4 с iOS SDK и рантаймом симулятора установлен и проверен, автологин и авто-выключение проверены, мост отвечает, знание обновлено.
