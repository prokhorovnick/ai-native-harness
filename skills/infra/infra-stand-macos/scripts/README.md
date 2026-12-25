# Скрипты скилла `manage-macos`

Драйвер консоли, скрипты сборки образа macOS и исходники установленного моста `macos`. Файлы скопированы без изменений: драйвер и сборщик — с машины-сборщика и из временного каталога офиса, мост — из `~/.local/share/manage-macos/bridge/`.

Обозначения статуса: ✅ — проверено на этой платформе (отчёты 04–20); 📄 — взято из спецификации или описи сборщика, на этой платформе не проверялось; 📚 — взято из внешних источников, не проверялось.

Секретов и их значений в каталоге нет: драйвер читает доступы из `~/.config/manage-macos/secrets.json`, которого в репозитории нет, и наружу печатает только имя поля и длину значения.

## `console/` — драйвер VNC-консоли CloudCore

- `console.mjs` — драйвер RFB-over-WebSocket: `capture`, `key`, `type`, `type-file`, `release`, `type-secret`, `click`, `wait`, `press`, `cursor`, `clickat`, `rel`, `burst`, `record`. Конфигурация — `~/.config/manage-macos/secrets.json`, `config.json` или `MANAGE_MACOS_SERVER_ID`; каталог конфигурации переопределяется `MANAGE_MACOS_CONFIG_DIR`. У `type-file` задержка на символ задаётся `CONSOLE_TYPE_DELAY_MS`, пауза после подключения — `CONSOLE_SETTLE_MS`; в тексте файла `\x03` означает Ctrl+C.
- `vnc.mjs` — RFB-клиент для Screen Sharing macOS (TCP, аутентификация Apple Remote Desktop): `capture`, `key`, `type`, `type-env`, `type-secret`, `click`. Пароль пользователя стенда берётся из `MACOS_VNC_PASSWORD` или из профиля `~/.config/manage-macos/secrets.json`; значения не печатаются. Для заглавных букв и знаков отправляется keysym самого символа.
- `package.json`, `package-lock.json` — зависимости: `pngjs` 7.0.0, `rfb2` 1.1.0, `ws` 8.23.3.
- `requirements.txt` — те же версии списком (`pngjs@7.0.0`, `rfb2@1.1.0`, `ws@8.23.3`).

📄 Установка зависимостей из этой копии не выполнялась: в пилоте драйвер запускался из временного каталога офиса. Перед первым запуском в `console/` нужен `npm ci`; каталог `node_modules` в репозиторий не попадает (`.gitignore`).

## `bridge/` — исходники установленного моста `macos`

Копия исходников моста, установленного в офисе (`~/.local/share/manage-macos/bridge/`), без `node_modules`, секретов и значений:

- `server.mjs` — MCP-сервер (stdio), 14 инструментов, маршрутизация, логи в stderr;
- `lib/openstack.mjs` — Keystone-токен, каталог, статус, `os-start`, `os-stop`;
- `lib/ssh.mjs` — ssh/scp без локальной оболочки; `-o KexAlgorithms=ecdh-sha2-nistp256` для `ssh` и `scp`;
- `lib/vnc.mjs` — одна rfb2-сессия, очередь операций, снимок, ввод, прокрутка;
- `lib/guard.mjs` — проверки готовности SSH/VNC, `who`, чтение `idle-shutdown.json`;
- `package.json`, `package-lock.json` — зависимости: `@modelcontextprotocol/sdk` 1.32.2, `rfb2` 1.1.0, `pngjs` 7.0.0.

Конфигурация моста и секреты в репозиторий не попадают: `~/.config/manage-macos/config.json` и `~/.config/manage-macos/secrets.json` (0600).

## `pkg/` — несекретные исходники пакета установки 1.2

Исходники пакета `admin-skipsetup.pkg` 1.2 (product archive, product id `com.manage-macos.admin-skipsetup`, неподписанный), снятые с раздела recovery стенда:

- `Distribution` — product archive: product id, версия 1.2, choice, `pkg-ref #admin-skipsetup.pkg`;
- `PackageInfo` — component-пакет 1.2: payload, `<scripts><postinstall file="./postinstall"/></scripts>`;
- `postinstall` — основной скрипт установки: определяет том Data по группе томов APFS, создаёт `tester` через `dscl`, задаёт пароль через `dscl -passwd` из `kcpassword` (декодирование в памяти), настраивает `admin` и `com.apple.access_ssh`, `authorized_keys`, автологин, `kcpassword`, `launchctl enable system/com.openssh.sshd`, ставит firstboot-демон, делает обратное чтение и отчёт;
- `manage-macos-firstboot.sh` — скрипт firstboot-демона: пароль при отсутствии `ShadowHashData`, SSH и Remote Login, `kickstart` Screen Sharing, проверка состояния;
- `com.manage-macos.firstboot.plist` — LaunchDaemon первого запуска;
- `com.manage-macos.mtu.plist` — LaunchDaemon, задающий MTU 1400 на `en0` при каждой загрузке (сеть облака между виртуальными машинами — 1400 байт);
- `meta.json` — машиночитаемое описание пакета и состава, sha256 сохранённых исходников;
- `README.md` — состав пакета и перечень исключённых файлов.

В репозиторий не попали секреты и производные пакета: `tester.plist`, `shadowhash.b64`, `kcpassword`, `authorized_keys`. Пакет собирается на сборщике через `xar` и `bomutils`; в `postinstall` остались адреса сборщика отчёта (HTTP-доставка отчёта).

## `builder/` — сборка образа и конфигурация OpenCore

Скрипты написаны под Debian-сборщик и содержат абсолютные пути `<каталог сборщика>`.

- `build_efi.py` — первичная сборка `boottree/EFI` (OpenCore 1.0.8, драйверы, ACPI, кексты, `config.plist`), ESP 512 MiB, `combined.raw` 70 GiB, qcow2 и `build_meta.json`.
- `update_efi.py` — удаляет `SSDT-USBX.aml` из конфигурации и папки, пересобирает ESP в `combined.raw` и qcow2; опции `MACOS_BUILDER_ESP_EXTRA` (дополнительные файлы в корень ESP) и `MACOS_BUILDER_SKIP_CONVERT` (не конвертировать в qcow2).
- `build_install_image.py` — собирает образ для установки без сети: добавляет `apfs.efi` в `UEFI → Drivers` (драйвер должен лежать в `boottree/EFI/OC/Drivers`), задаёт `boot-args`, кладёт пакет установки и сценарий в свободную область `combined.raw` (смещение 4 GiB) и конвертирует в qcow2; печатает смещения, размеры и md5 пакета для команд `dd` в recovery.
- `update_recovery.py` — переписывает HFS-раздел recovery 15.6.1 в `combined.raw` (пересоздаёт раздел 2 с другим размером).
- `patch_opencore_i440.py` — воспроизводимый патч OpenCore 1.0.8 RELEASE под i440fx: `0x3b000/0x3b002/0x3b080/0x3b040 → 0xb000/0xb002/0xb080/0xb040`; печатает SHA-256 результата.
- `patch_presinstall.py` — вариант конфигурации со всеми плагинами VoodooPS2: `ProvideCurrentCpuInfo=true`, `Timeout=30`, `boot-args=keepsyms=1 -v`, ROM порта инстанса, установка `OpenCore-release-patched.efi`.
- `patch_kbd_v2.py` — вариант «только клавиатура»: `VoodooPS2Controller` и `VoodooPS2Keyboard` включены, `VoodooInput`/`VoodooPS2Mouse`/`VoodooPS2Trackpad` выключены; подменяет бинарники на DEBUG-сборку 2.3.7 и печатает их SHA-256.
- `patch_finalboot.py`, `patch_hpet.py`, `patch_i440.py`, `patch_ignore_link.py`, `patch_debug.py` — промежуточные патчи конфигурации из исследования.
- `query_recovery.py` — опрос каталога recovery Apple; требует `<каталог сборщика>/OSX-KVM/fetch-macOS-v2.py`.
- `download_debian.py` — загрузка образа `Debian-13-amd64` из Glance для q35-теста; требует `<каталог сборщика>/os/os_cloud.py`.
- `build_meta.json` — метаданные сборки (серийный номер, MLB, UUID, ROM, версии кекстов, SHA-256 и размер qcow2) создаёт `build_efi.py`; в поставке файла нет.
- `set_platform_info.py` — заполняет в `config.plist` идентификаторы виртуальной машины (ROM порта инстанса, серийный номер, MLB, UUID) перед сборкой образа.
- `boottree/EFI/OC/config.plist` — финальная конфигурация OpenCore с машины-сборщика. Проверено чтением файла: `Timeout=30`, `boot-args=keepsyms=1 -v`, `ProvideCurrentCpuInfo=true`, `DummyPowerManagement=true`, `ACPI → Add` — только `SSDT-EC.aml`, `MCEReporterDisabler` с `MinKernel 21.0.0`, у VoodooPS2 включены контроллер и клавиатура, `VoodooInput`/`VoodooPS2Mouse`/`VoodooPS2Trackpad` выключены, `iMac19,1`, ROM порта инстанса, `ProvideConsoleGop=true` в `UEFI → Output`.
- `boottree/EFI/OC/ACPI/SSDT-EC.aml` — ACPI-таблица из OSX-KVM.
- `dl/sha256.txt` — SHA-256 RELEASE-архивов: OpenCore 1.0.8, Lilu 1.7.2, VirtualSMC 1.3.8, WhateverGreen 1.7.1, VoodooPS2Controller 2.3.7.

Серийный номер, MLB и UUID в `config.plist` и `build_meta.json` — сгенерированные идентификаторы виртуальной машины, не учётные данные.

📄 Для DEBUG-попытки использовался архив `VoodooPS2Controller-2.3.7-DEBUG.zip` с SHA-256 `634814848a9e05bf1d9c10d106977a849393c37e80c2f8beb81ade0691bc803c`; бинарники после патча: контроллер `43c96921…`, клавиатура `b23cc5f4…`. Самого архива в репозитории нет.

## Чего в копии нет

Бинарников `OpenCore.efi`, кекстов и драйверов, архивов из `dl/`, клона OSX-KVM, образов recovery, DEBUG-сборок, `os_cloud.py` и `fetch-macOS-v2.py`. Собрать образ только из этой копии нельзя — нужен сборщик с исходными материалами.

## Порядок повторной сборки 📄

По файлам сборщика; из копии в репозитории не выполнялся.

1. На Debian-сборщике задать `MACOS_BUILDER_ROOT`, разложить в `<каталог сборщика>/dl/` и `<каталог сборщика>/OSX-KVM/` исходные архивы и клон OSX-KVM; recovery `BaseSystem.img` 15.6.1 — в `<каталог сборщика>/recovery/com.apple.recovery.boot/`. Хеши RELEASE-архивов — `dl/sha256.txt`.
2. Запустить `build_efi.py` (создаёт `boottree/EFI`, `esp.img`, `combined.raw`, qcow2).
3. `python3 patch_opencore_i440.py <каталог сборщика>/boottree/EFI/OC/OpenCore.efi <каталог сборщика>/OpenCore-release-patched.efi` (при необходимости положить результат в `boottree/EFI/OC/OpenCore.efi`).
4. `python3 update_recovery.py` (исправляет размер HFS-раздела recovery в `combined.raw`).
5. Выбрать вариант конфигурации: `patch_presinstall.py` (все плагины) или `patch_kbd_v2.py` (только клавиатура, DEBUG; требует скачанного `VoodooPS2Controller-2.3.7-DEBUG.zip`).
6. Положить `apfs.efi` из раздела восстановления macOS (`usr/standalone/i386/apfs.efi`) в `boottree/EFI/OC/Drivers` и запустить `python3 build_install_image.py` (пересобирает ESP, добавляет драйвер APFS в конфигурацию, пишет пакет и сценарий в свободную область и конвертирует в qcow2).
7. Загрузить qcow2 в Glance под нужным именем со свойствами `architecture=x86_64 hw_firmware_type=uefi hw_disk_bus=sata hw_vif_model=vmxnet3` (без `hw_machine_type`, `hw_pointer_model`). Порт для виртуальной машины создаёт Nova: с заранее созданным портом свойство `hw_vif_model` в этом облаке не применяется, а драйвера virtio-net в macOS нет.

Известные ограничения: клавиатура через консоль CloudCore (PS/2) работает только при первом включении виртуальной машины, мышь не работает; экран и ввод в установленной системе — через Screen Sharing/VNC — `references/known-issues.md`, раздел 7.
