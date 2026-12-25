# Стенд macOS с нуля: полная цепочка

Порядок для нового стенда `<product>-vm-macos`: скачивание → сборка образа и настройка загрузчика → установка macOS → постустановка → Xcode. Подробности шагов — `references/deploy.md`, `infra-stand/references/console.md`, `references/management.md`, `references/known-issues.md`; здесь сквозной порядок.

## 1. Скачивание и сборка образа

- Recovery: скрипт получения образа macOS, затем перевод в образ диска. Контрольные суммы — `scripts/builder/dl/sha256.txt`.
- Компоненты загрузчика и расширения ядра: версии и контрольные суммы — там же.
- Сборка образа — `scripts/builder/` (`build_efi.py`, `update_recovery.py`, `update_efi.py`, `patch_opencore_i440.py`); готовый образ загружается в каталог образов; пакет установки кладётся в корень раздела recovery.

## 2. Предварительная настройка загрузчика

- Патч `OpenCore.efi` под i440fx — `scripts/builder/patch_opencore_i440.py`. Признак успеха: «Timer address … from PMC PIIX4 ACPI», ядро загружается.
- Конфигурация `config.plist` — `references/deploy.md` §2.
- **Пикер (`Misc → Boot → PickerMode`)**: `External` синтетический ввод консоли не принимает — `click`, `key Down`, `key Enter` без эффекта. Рабочий вариант — `PickerMode=Builtin` (текстовый пикер): `Down` выбирает «macOS Base System», `Enter` загружает recovery, клавиатура в recovery работает. Установка начинается с выбора тома в пикере, поэтому образ для установки через консоль собирается с `Builtin`.
- Идентификаторы виртуальной машины — `scripts/builder/set_platform_info.py`: ROM должен совпадать с MAC-адресом порта инстанса.

## 3. Инстанс и установка macOS

1. Флейвор, сеть, группа безопасности (22, 2222, 5900, 5901 и ICMP с IP офиса), ключевая пара — из профиля стенда.
2. Экран и ввод — консоль noVNC: `POST /servers/{id}/action {"os-getVNCConsole": {"type": "novnc"}}`, драйвер `infra-stand-macos/scripts/console/console.mjs` (перед первым запуском `npm ci`). Эндпоинт `/remote-consoles` отвечает `404` — использовать `os-getVNCConsole`.
3. В recovery: `ifconfig en0 mtu 1400`, затем `diskutil addPartition disk0s2 APFS MACOS 0`.
4. Установка: `"/Install macOS Sequoia.app/Contents/Resources/startosinstall" --agreetolicense --volume /Volumes/MACOS --nointeraction --installpackage /admin-skipsetup.pkg`. После каждого `MACH Reboot` — жёсткая перезагрузка через API облака.
5. **Сеть для установщика в приватном контуре**: установщик сам скачивает нагрузку с CDN Apple, а приватные машины выходят в интернет только через прикладной прокси управляющей машины; в recovery нет SystemConfiguration: `preferences.plist` только для чтения, `networksetup` и `scutil` недоступны. На управляющей машине: alias-адрес в подсети стенда с разрешённой парой адресов порта, прямой DNS-форвардер, переопределение хостов Apple на адрес прокси, SNI-форвардер на 443 и 80 (TLS до CDN, без подмены), правила группы безопасности для 443 и 80 из подсети стенда. Признак успеха — установщик качает с CDN Apple; ошибка «Failed to download required installer asset (com.apple.MobileAsset_MacSoftwareUpdate.plist)» означает, что сеть не починена. Адреса и имена сервисов — в знании проекта, в скилл не зашиваются.
6. Пакет установки создаёт пользователя `tester`, SSH по ключу и firstboot-демон. Остальное — `references/management.md`: `sshd_config`, Screen Sharing, автологин, имена, время, IPv6, MTU 1400, Command Line Tools, «лёгкость», обои, авто-выключение.

## 4. Xcode

Полный Xcode нужен там, где сборка идёт через `xcodebuild` (проекты Xcode, iOS, симулятор, Instruments, Interface Builder); сборка через `flutter build macos` тоже вызывает `xcodebuild`, которого в Command Line Tools нет. Что десктопной сборке macOS хватает одних Command Line Tools — не проверено: пока нет успешной сборки на стенде с одними CLT, считать это доказанным нельзя. Если сборка без полного Xcode не идёт, полный Xcode нужен и для десктопной сборки.

Что нужно для Xcode на стенде:

- Совместимая с архитектурой стенда версия Xcode; версия, не поддерживающая архитектуру хоста, не устанавливается.
- iOS SDK и рантайм симулятора требуемой версии.
- Лицензия принята, `xcodebuild -runFirstLaunch` выполнен; после пересоздания стенда или установки другого Xcode — выполнить снова.

### 4.1. Основной путь — независимая установка

Xcode ставится на чистый стенд самостоятельно, другой стенд для этого не требуется.

**Решение заказчика:** вход в Apple ID и полный Xcode с iOS SDK и рантаймом симулятора обязательны для каждого macOS-стенда; без них стенд не считается развёрнутым. Сессия Apple ID на стенде остаётся.

1. **Войти в Apple ID на стенде** до установки Xcode:
   - Логин и пароль Apple ID — ключи `APPLE_ID` и `APPLE_ID_PASSWORD` в хранилище офиса; значения берутся только механизмом `office-secrets`, не печатаются и не копируются в репозиторий и отчёт.
   - Ключей нет — запросить их приватной карточкой через механизм `office-secrets` и сохранить в постоянное хранилище; без них установка Xcode блокируется.
   - Вход выполняется на стенде через VNC; при запросе двухфакторной аутентификации одноразовый код запрашивается у заказчика и не сохраняется.
   - Проверка: на стенде выполнен вход в Apple ID; факт и дата входа записаны в отчёт без значений секретов.
2. Получить дистрибутив Xcode: официальная загрузка с сайта разработчика Apple либо менеджер версий Xcode под вошедшим Apple ID; оба пути требуют Apple ID. Архив Xcode в хранилище офиса отсутствует; при появлении путь записать в знание проекта. Скачивать на стенд: файл большой, в офис большие файлы не класть; в приватном контуре — схема доступа из п. 3.5.
3. Установить на стенде:
   - распаковать архив и положить в `/Applications/Xcode.app`; владелец `root:wheel`, права 755;
   - `sudo xcode-select -s /Applications/Xcode.app/Contents/Developer`;
   - `sudo xcodebuild -runFirstLaunch`; при необходимости `sudo xcodebuild -license accept`;
   - проверка: `xcodebuild -version`; `xcodebuild -showsdks` содержит `iphonesimulator`; `xcrun --show-sdk-path`.
4. Рантайм симулятора: `xcodebuild -downloadPlatform iOS` — доступ к CDN Apple; в приватном контуре — схема из п. 3.5. Проверка: `xcrun simctl list runtimes` содержит установленный рантайм iOS, `xcrun simctl list devices` показывает доступный симулятор.
5. Сессия Apple ID на стенде остаётся; в отчёте фиксируется факт входа и проверка Xcode и симулятора.
6. **Симулятор iOS:** перед первой загрузкой выполнить «лёгкость» (`references/management.md` §3), дождаться окончания сканирования защиты после установки Xcode и рантайма. Первую загрузку **не прерывать** — `references/known-issues.md` §4b.
7. **Проверка через менеджер версий Xcode:** CLI-менеджер запрашивает Apple ID, пароль и одноразовый код двухфакторной аутентификации, скачивает Xcode и распаковывает его без GUI. Затем приложение переносится в `/Applications/Xcode.app`, выбирается инструментами `xcode-select`, принимается лицензия и выполняется первый запуск.

### 4.2. Запасной путь — копирование с другого стенда

Только если независимая установка недоступна. На чистом стенде, когда другого стенда нет, этот путь не работает: он опирается на Xcode, уже стоящий на другом стенде.

1. На стенде-источнике: `sudo rsync -a /Applications/Xcode.app/ /tmp/Xcode.app/` и передать по SSH.
2. На новом стенде положить в `/Applications/Xcode.app` (`root:wheel`, 755), дальше — шаги 2–4 п. 4.1.

## 5. Чего нет в репозитории

Пакет установки, образ стенда, `kcpassword`, хеш пароля и `authorized_keys` не публикуются (`references/deploy.md` §5). Исходники: `scripts/builder/`, `scripts/console/`, `scripts/bridge/`, `scripts/pkg/`.
