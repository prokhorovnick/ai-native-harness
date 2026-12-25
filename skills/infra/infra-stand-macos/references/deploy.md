# Установка macOS на инстанс облака

Проверенный путь: от пустого инстанса до установленной macOS. Установка с пакетом пропускает Setup Assistant и доводит до рабочей системы. Шаги постустановки — `references/management.md`, разделы 2–4.

## 1. Что выяснено про платформу

- Вложенной виртуализации нет: на инстансе `grep -c -E ' (vmx|svm) ' /proc/cpuinfo` → `0`, `/dev/kvm` отсутствует; macOS ставится прямо на инстанс, без QEMU внутри.
- Тома в этом аккаунте не работают: используется единый дисковый образ.
- Свойства образа: `architecture=x86_64`, `hw_firmware_type=uefi`, `hw_disk_bus=sata` — принимаются. `hw_pointer_model=usb` и `os_type=macos` API отклоняет. `usbtablet` принимается, но указатель в macOS не двигается. Экран работает через virtio-gpu.
- Тип машины: `hw_machine_type=q35` не подходит — сетевая карта оказывается за корневым портом PCIe, у которого не выставлен статус линии, и macOS не публикует сеть. Рабочий вариант — i440fx (свойство `hw_machine_type` не задаётся).
- Спасательный режим на UEFI-инстансе не поддерживается; попытка переводит инстанс в ошибку.
- SSH с офиса на инстанс зависает на обмене ключами, если на инстансе MTU 1500; лечится `mtu 1400`. После перезапуска инстанса настройка слетает.

## 2. Образ

- Единый образ с разметкой GPT: раздел 1 — EFI FAT32 с загрузчиком; раздел 2 — HFS+ с recovery; свободное место под APFS (раздел создаётся уже в recovery).
- Версии и контрольные суммы компонентов загрузчика и recovery — `scripts/builder/dl/sha256.txt`; скилл их не хранит.
- Recovery: `python3 fetch-macOS-v2.py --action download -b <сборка>`, затем перевод в образ диска (`dmg2img`).
- Загрузчик на i440fx без патча падает при инициализации управления питанием: он ищет контроллер PIIX4 по другому адресу. В `OpenCore.efi` заменяются четыре константы адреса; скрипт патча — `scripts/builder/patch_opencore_i440.py`. Признак успеха: «Timer address … from PMC PIIX4 ACPI», ядро загружается.
- Конфигурация загрузчика — `scripts/builder/boottree/EFI/OC/config.plist`: набор драйверов и расширений ядра, `DummyPowerManagement=true`, `ProvideCurrentCpuInfo`, `DisableLinkeditJettison`, `ForceSecureBootScheme`, `boot-args=keepsyms=1 -v`, `csr-active-config=0`, `SecureBootModel=Disabled`, `Vault=Optional`, профиль платформы `iMac19,1`, одна таблица ACPI `SSDT-EC.aml`, `ProvideConsoleGop=true`. Идентификаторы виртуальной машины (ROM порта инстанса, серийный номер, MLB, UUID) заполняются `scripts/builder/set_platform_info.py` перед сборкой.
- Пикер: для установки через консоль облака образ собирается с `PickerMode=Builtin` — пикер `External` синтетический ввод не принимает.

## 3. Инстанс и установка до Setup Assistant

1. Флейвор, сеть, группа безопасности (22, 2222, 5900, 5901 и ICMP с IP офиса) и ключевая пара — из профиля стенда.
2. Загрузка recovery, проверка сети: адрес по DHCP; затем `ifconfig en0 mtu 1400`.
3. Раздел под систему: `diskutil addPartition disk0s2 APFS MACOS 0`.
4. Установка: `"/Install macOS Sequoia.app/Contents/Resources/startosinstall" --agreetolicense --volume /Volumes/MACOS --nointeraction`. Установщик сам скачивает актуальную систему.
5. Перезагрузки: macOS на i440fx завершает перезагрузку ошибкой и зависает; после каждого `MACH Reboot` инстанс перезагружается жёстко через API облака.
6. Итог: меню загрузчика с записями системы и recovery, загрузка до Setup Assistant.
7. Мышь в Setup Assistant работает при включённом драйвере указателя PS/2 (относительный указатель).

Экран и ввод на этом этапе — `infra-stand/references/console.md`. Дальше — блокер клавиатуры: `references/known-issues.md`.

## 4. Установка с пакетом

Способ доводит до рабочей системы: Setup Assistant пропускается, пользователь `tester` создаётся с паролем, SSH отвечает по ключу.

### 4.1. Что в пакете

- Product archive с product id `com.manage-macos.admin-skipsetup`, неподписанный, лежит в корне раздела recovery (`/admin-skipsetup.pkg`) и встроен в образ.
- Неподписанный пакет установщик принимает: `pkgutil --check-signature` показывает `Status: no signature`, `installer -showChoicesXML` отдаёт choice.
- `Scripts`: `kcpassword`, `authorized_keys`, `tester.plist`, `com.apple.loginwindow.plist`, `shadowhash.b64`.

### 4.2. Что пакет закрывает

- Пользователь `tester` через `dscl -f "$DS" localonly -create …` с атрибутами `UserShell`, `RealName`, `UniqueID`, `PrimaryGroupID`, `NFSHomeDirectory`.
- Пароль: `kcpassword` расшифровывается в памяти и задаётся через `dscl -f "$DS" localonly -passwd /Local/Default/Users/tester …`; `ShadowHashData` читается обратно.
- Группы `admin` и `com.apple.access_ssh`, `Users/tester/.ssh/authorized_keys`, `.skipbuddy`, `autoLoginUser`, `kcpassword`, `.AppleSetupDone`.
- `launchctl enable system/com.openssh.sshd` и firstboot-демон `/Library/LaunchDaemons/com.manage-macos.firstboot.plist` + `/usr/local/sbin/manage-macos-firstboot.sh` (пароль, Remote Login, запуск Screen Sharing).

### 4.3. Что пакет не закрывает

Делается вручную по `references/management.md`: `sshd_config`, переключение Screen Sharing, автологин, имена, время, IPv6, MTU, Command Line Tools, «лёгкость», обои, авто-выключение.

### 4.4. Команда установки, том Data, отчёт

```
"/Install macOS Sequoia.app/Contents/Resources/startosinstall" --agreetolicense --volume /Volumes/MACOS --nointeraction --installpackage /admin-skipsetup.pkg
```

Определение тома Data:

- В среде установки `$3` равен `/` — это среда установки, а не установленная система; писать в `$3` нельзя.
- Том Data определяется по группе томов APFS: `diskutil apfs listVolumeGroups -plist`; в группе с системным томом берётся том с ролью `Data` и его точка монтирования (при необходимости `diskutil mount`); проверяются запись, `Users` и база пользователей.

Отчёт `postinstall` содержит `$3`, `mount`, `diskutil list`, `diskutil apfs listVolumeGroups`, выбранные корни, коды возврата, обратное чтение и итог по пунктам. Доставка: `/var/log/install.log`, файл на томе Data и копия на раздел recovery. Сетевая доставка отчёта не выполняется.

### 4.5. Грабли

- `GeneratedUID` через `dscl -create` даёт ошибку прав — не нужен: группа `admin` обновляется через `GroupMembership` и GUID в `GroupMembers`.
- Прямая запись в `dslocal/users/tester.plist` и `launchd/disabled.plist` из `postinstall` запрещена; пароль задаётся через `dscl -passwd`, SSH — через `launchctl enable` и firstboot-демон.
- `autoLoginUser`, записанный из `postinstall`, после первой загрузки может отсутствовать; после SSH проверить и повторить `defaults write`, перезагрузить.
- `startosinstall` на i440fx завершает перезагрузку зависанием; после каждого `MACH Reboot` — жёсткая перезагрузка.
- Сеть: после установки MTU 1500; выставить `ifconfig en0 mtu 1400` и `networksetup -setMTU Ethernet 1400`; в recovery — `ifconfig en0 mtu 1400`.
- Первый SSH-вход после установки: очистить `known_hosts` (хешированные записи `ssh-keygen -R` не удаляет) и использовать `-o KexAlgorithms=ecdh-sha2-nistp256`.
- Пакет собирается на сборщике: `xar --compression none`, `Scripts` в формате `odc`; сжатый `xar` и другой формат `Scripts` установщик не применяет.

### 4.6. Ограничения

- `kcpassword` — XOR-обфускация, пароль `tester` восстановим из пакета и образа. Пакет и образ не публиковать и не класть в репозиторий.
- `shadowhash.b64` в пакете не используется: прямая запись хеша запрещена, пароль задаётся через `dscl -passwd`.
- `postinstall` выполняется в песочнице установщика пакетов на первой загрузке, `$3` = `/`.

### 4.7. Исходники пакета

Несекретные исходники пакета лежат в `scripts/pkg/`: `Distribution`, `PackageInfo`, `postinstall`, `manage-macos-firstboot.sh`, `com.manage-macos.firstboot.plist`, `meta.json`, `README.md`. Секретные файлы пакета (`tester.plist`, `shadowhash.b64`, `kcpassword`, `authorized_keys`) в репозиторий не попадают.

## 5. Чего нет в репозитории

- Пакета установки, образа стенда, `kcpassword`, хеша пароля и `authorized_keys` — они содержат восстановимый пароль `tester` или ключ доступа и не публикуются.
- Есть в репозитории: `scripts/builder/` (сборка образа и конфигурация загрузчика), `scripts/console/` (драйвер консоли), `scripts/bridge/` (исходники моста `macos`), `scripts/pkg/` (несекретные исходники пакета).
