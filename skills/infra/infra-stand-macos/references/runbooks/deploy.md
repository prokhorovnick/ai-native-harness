# Развернуть или пересоздать macOS-стенд

Цель: стенд `<product>-vm-macos` с установленной macOS, пользователем `tester`, SSH по ключу, Screen Sharing и авто-выключением.

Предусловия: решение designer; профиль доступа CloudCore и ключ пароля; образ `macos-opencore-boot-gui` в Glance (собран `scripts/builder/build_install_image.py`: драйвер APFS, параметры загрузки `keepsyms=1 -v`, пакет установки и сценарий установки в свободной области диска); IP сервера офиса; ключ SSH стенда.

Входные данные: имя стенда (с префиксом продукта), флейвор, сеть, IP офиса, имя группы безопасности и ключевой пары.

Подробности платформы, пакета и грабли — `references/deploy.md`; постустановка и авто-выключение — `references/management.md`; клавиатура, сеть и драйвер APFS — `references/known-issues.md`; полная цепочка «с нуля» и Xcode — `references/from-scratch.md`. Пересоздание из образа целиком проверяется отдельным поручением; результат фиксируется в отчёте.

### Шаг 1. Проверить образ и доступ

- Предусловие: профиль и ключ пароля доступны.
- Команда: `python3 infra-cloudcore/scripts/cc.py auth`; `python3 infra-cloudcore/scripts/cc.py images`
- Ожидается: доступ есть; образ `macos-opencore-boot-gui` со статусом `active`.
- Проверка: образ присутствует в списке.
- Если не так: образ отсутствует — на сборщике положить `apfs.efi` (из раздела восстановления macOS: `usr/standalone/i386/apfs.efi`) в `boottree/EFI/OC/Drivers`, выполнить `python3 scripts/builder/build_install_image.py`, загрузить полученный qcow2 в Glance со свойством `hw_vif_model=vmxnet3`; доступ не работает — `infra-cloudcore/references/diagnose.md`.
- Повторный запуск: безопасен.

### Шаг 2. Подготовить ключ и группу безопасности

- Предусловие: шаг 1 прошёл; есть публичный ключ стенда.
- Команда: `python3 infra-cloudcore/scripts/cc.py keypair-ensure --name macos-vm --public-key-file ~/.config/manage-macos/id_ed25519.pub`; `python3 infra-cloudcore/scripts/cc.py secgroup-ensure --name macos-vm --rule tcp:22 --rule tcp:2222 --rule tcp:5900 --rule tcp:5901 --rule icmp --cidr <office_ip>/32`
- Ожидается: ключевая пара и группа безопасности созданы.
- Проверка: `cc.py keypairs` и `cc.py secgroups` содержат `macos-vm`.
- Если не так: ошибка API — `infra-cloudcore/references/diagnose.md`.
- Повторный запуск: идемпотентен.

### Шаг 3. Создать сервер

- Предусловие: шаг 1 прошёл; имя начинается с префикса продукта. Порт заранее не создаётся: свойство образа `hw_vif_model=vmxnet3` в этом облаке применяется только к портам, которые создаёт Nova, а драйвера virtio-net в macOS нет.
- Команда: `python3 infra-cloudcore/scripts/cc.py create --name <product>-vm-macos --flavor <flavor> --image macos-opencore-boot-gui --network <network> --keypair macos-vm --secgroup macos-vm --prefix <префикс> --wait 600`
- Ожидается: `id`, `status=ACTIVE`, `ipv4`.
- Проверка: `python3 infra-cloudcore/scripts/cc.py servers --prefix <префикс>` содержит `<product>-vm-macos` со статусом `ACTIVE`.
- Если не так: код 3 — сервер уже есть, дубль не создаётся; `ERROR` — прочитать `fault`.
- Повторный запуск: при существующем сервере выводит его `id`.

### Шаг 4. Открыть консоль

- Предусловие: шаг 3 прошёл; есть `id` сервера.
- Команда: `python3 infra-cloudcore/scripts/cc.py console --id <id> --out <файл>`; в каталоге драйвера `scripts/console/` выполнить `npm ci`; работать драйвером `scripts/console/console.mjs`.
- Ожидается: адрес консоли получен; драйвер подключается.
- Проверка: файл с адресом существует; драйвер отдаёт кадр.
- Если не так: адрес не получен — перечислить проверенные каналы в отчёте.
- Повторный запуск: адрес одноразовый, при повторе получается новый.

### Шаг 5. Открыть Terminal в графической recovery

- Предусловие: шаг 4 прошёл; ВМ только что создана — клавиатура в macOS работает только при первом включении, после жёстких перезагрузок она работает лишь в меню загрузчика.
- Команда: в меню OpenCore выбрать `2. macOS Base System` (стрелка вниз, Enter) и дождаться окна утилит; драйвером консоли `scripts/console/console.mjs` выполнить `key ctrl+f2`, стрелками вправо перейти к меню Utilities, стрелкой вниз открыть его, стрелкой вниз выбрать Terminal, `key enter`. Перед каждой вводимой командой добавлять перевод строки: первый символ после нового VNC-соединения может потеряться.
- Ожидается: открыто окно Terminal с приглашением `-bash-3.2#`.
- Проверка: снимок консоли показывает окно терминала.
- Если не так: меню не открывается — повторить `key ctrl+f2` и сверить подсветку по снимку; клавиатура не работает — ВМ уже перезагружалась, пересоздать сервер (шаг 3).
- Повторный запуск: безопасен до первой перезагрузки ВМ.

### Шаг 6. Запустить установку

- Предусловие: шаг 5 прошёл; смещения и размеры файлов известны из вывода сборщика образа (`pkg: skip … count …`, `script: skip … count …`).
- Команда: в терминале recovery: `mount -uw /`; `mkdir -p /Library/Zephyr /Library/Logs`; `dd if=/dev/disk0 of=/Library/Zephyr/admin-skipsetup.pkg bs=1 skip=<смещение пакета> count=<размер>`; `dd if=/dev/disk0 of=/Library/Zephyr/zephyr-install.sh bs=1 skip=<смещение сценария> count=<размер>`; `md5 /Library/Zephyr/admin-skipsetup.pkg`; `sh /Library/Zephyr/zephyr-install.sh 2>&1 | tee /Library/Logs/zephyr-install.log`
- Ожидается: создаётся раздел APFS `MACOS`, пакет копируется (md5 совпадает с выводом сборщика), `startosinstall` готовит установщик (индикатор подготовки может показывать значения больше 100%), затем система перезагружается (`MACH Reboot`). После `python3 infra-cloudcore/scripts/cc.py power --id <id> hard-reboot` загрузчик сам загружает установочный том, вторая стадия идёт с экраном прогресса («About N minutes remaining»).
- Проверка: в терминале видны строки `ZEPHYR pkg copy rc=0`, `ZEPHYR installer: /Install macOS Sequoia.app`; после перезагрузки — экран с логотипом Apple и оценкой времени.
- Если не так: `pkg copy rc≠0` — раздел не создан, смотреть вывод `diskutil list` в журнале; `installer:` пустой — проверить `/Install macOS*.app`; зависание после `MACH Reboot` — жёсткая перезагрузка; в меню загрузчика нет установочного тома — в образе нет `apfs.efi` (шаг 1).
- Повторный запуск: повторный `startosinstall` на тот же том не выполняется — сначала проверить состояние.

### Шаг 7. Проверить первый вход по SSH

- Предусловие: шаг 6 прошёл; система загрузилась, сеть поднята по DHCP на адаптере vmxnet3 (MTU 1400 задаёт демон пакета).
- Команда: очистить `known_hosts` для адреса; `ssh -i ~/.config/manage-macos/id_ed25519 -o KexAlgorithms=ecdh-sha2-nistp256 tester@<ip> sw_vers`; затем `ssh -i ~/.config/manage-macos/id_ed25519 -o KexAlgorithms=ecdh-sha2-nistp256 tester@<ip> ifconfig en0`.
- Ожидается: версия macOS; SSH по ключу работает; `mtu 1400` на `en0`.
- Проверка: `sw_vers` возвращает версию.
- Если не так: ключ не подошёл — сверить ключевую пару (шаг 2); обмен ключами зависает — MTU 1500, применить 1400; сети нет — проверить `ifconfig en0` и `netstat -rn`.
- Повторный запуск: безопасен.

### Шаг 8. Включить автологин

- Предусловие: шаг 7 прошёл.
- Команда: `sudo defaults write /Library/Preferences/com.apple.loginwindow autoLoginUser -string tester`; перезагрузка `python3 infra-cloudcore/scripts/cc.py power --id <id> hard-reboot`; `who`.
- Ожидается: `tester console` после перезагрузки.
- Проверка: `who` показывает `tester console`.
- Если не так: автологин не записан — повторить `defaults write` и перезагрузить.
- Повторный запуск: безопасен.

### Шаг 9. Включить Screen Sharing

- Предусловие: шаг 8 прошёл.
- Команда: вручную переключить Screen Sharing в System Settings → General → Sharing (через VNC).
- Ожидается: VNC на порту 5900 отвечает.
- Проверка: подключение к `<ip>:5900` устанавливается.
- Если не так: экран через консоль может не обновляться — состояние гостя оценивать по VNC и SSH.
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
- Команда: войти в Apple ID на стенде через VNC (System Settings → Apple ID / App Store); установить совместимый полный Xcode с iOS SDK и рантаймом симулятора по `references/from-scratch.md`, раздел 4; принять лицензию и выполнить `sudo xcodebuild -runFirstLaunch`.
- Ожидается: вход в Apple ID выполнен, Xcode установлен, iOS SDK и рантайм симулятора доступны.
- Проверка: `xcodebuild -version` → версия из профиля стенда; `xcodebuild -showsdks` содержит `iphonesimulator`; `xcrun simctl list runtimes` содержит рантайм iOS; в отчёте зафиксированы факт входа и версии без значений секретов.
- Если не так: нет ключей Apple ID или кода 2FA — стенд не сдаётся, блокер фиксируется в отчёте; ошибка лицензии/первого запуска — повторить `xcodebuild -license accept` и `xcodebuild -runFirstLaunch`.
- Повторный запуск: безопасен; при наличии Xcode и рантайма шаг не переустанавливает их без необходимости.

### Шаг 12. Настроить и проверить авто-выключение

- Предусловие: шаг 10 прошёл.
- Команда: раздел 4 `references/management.md`, конфигурация 30/70/60; сокращённая проверка — `idle_minutes: 1`, `grace_seconds: 30`.
- Ожидается: при простое стенд переходит в SHUTOFF; `vm_start` поднимает его.
- Проверка: сокращённая проверка пройдена; полная проверка выполняется отдельным поручением.
- Если не так: авто-выключение не настроено или не проверено — стенд не сдаётся.
- Повторный запуск: безопасен.

### Шаг 13. Установить мост и сдать

- Предусловие: шаг 11 прошёл.
- Команда: `mkdir -p ~/.local/share/manage-macos/bridge && cp -r scripts/bridge/. ~/.local/share/manage-macos/bridge/ && cd ~/.local/share/manage-macos/bridge && npm ci`; блок конфигурации MCP-сервера `macos` передать PM для meta; запись стенда в `knowledge.md` через `office-knowledge`; отметка шага плана.
- Ожидается: мост установлен; `vm_status` отвечает; знание обновлено.
- Проверка: `vm_status` → `ACTIVE`; запись найдена.
- Если не так: мост не запускается — вывод `node server.mjs`; регистрацию выполняет только meta. В блоке для meta путь к `server.mjs` сверить с фактическим каталогом установки.
- Повторный запуск: безопасен.

Критерий готовности: macOS установлена, SSH и VNC работают, вход в Apple ID выполнен, совместимый Xcode с iOS SDK и рантаймом симулятора установлен и проверен, автологин и авто-выключение проверены, мост отвечает, знание обновлено.
