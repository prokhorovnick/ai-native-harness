# Установка macOS на инстанс CloudCore

Проверенный путь: от пустого инстанса до установленной macOS. Установка с пакетом 1.2 (раздел 4) пропускает Setup Assistant и доводит до рабочей системы. Шаги постустановки — `references/management.md`, разделы 2–4; выполнены в A9.

Обозначения статуса: ✅ — проверено на этой платформе (отчёты 04–20); 📄 — взято из спецификации, не проверялось; 📚 — взято из внешних источников, не проверялось.

## 1. Что выяснено про платформу ✅

- Вложенной виртуализации нет: на `highload-4` `grep -c -E ' (vmx|svm) ' /proc/cpuinfo` → `0`, `/dev/kvm` отсутствует, CPU Intel Xeon (Skylake, IBRS), гипервизор KVM. Значит, macOS ставится прямо на инстанс, без QEMU внутри.
- Тома Cinder в этом аккаунте не работают: тестовый том 1 GiB перешёл в `error`. Поэтому используется единый дисковый образ.
- Свойства образа: `architecture=x86_64`, `hw_firmware_type=uefi`, `hw_disk_bus=sata` — принимаются. `hw_pointer_model=usb` и `os_type=macos` API отклоняет. `usbtablet` принимается, но указатель в macOS не двигается. `hw_vga_model=vmware` недоступен, экран работает через virtio-gpu `1af4:1050`.
- Тип машины: `hw_machine_type=q35` не подходит — сетевая карта оказывается за `pcie-root-port`, у которого QEMU не выставляет DLLLA (`IOPCIExpressLinkStatus=0x11`), macOS не публикует сеть; `pci-ignore-linkstatus` не помог. Рабочий вариант — i440fx (свойство `hw_machine_type` не задаётся).
- `os-server-rescue` на UEFI-инстансе не поддерживается (`400 Driver Error: no loader path specified and firmware auto selection disabled`); попытка перевела инстанс в `ERROR` и стоила одной установки.
- SSH с офиса на инстанс зависает на обмене ключами, если на инстансе MTU 1500; лечится `mtu 1400` на инстансе. После перезапуска инстанса настройка слетает.

## 2. Образ и текущие образы в Glance ✅

- Единый образ 70 GiB с разметкой GPT: раздел 1 — EFI FAT32 512 MiB с OpenCore; раздел 2 — Apple_HFS с recovery; свободное место под APFS (раздел создаётся уже в recovery).
- Версии и SHA-256: OpenCore 1.0.8 RELEASE `2011e8b7…`; Lilu 1.7.2 `53967d7d…`; VirtualSMC 1.3.8 `2e29a8aa…`; WhateverGreen 1.7.1 `1bfdd2d4…`; VoodooPS2Controller 2.3.7 RELEASE `d5483298…`; MCEReporterDisabler 0.5 (RehabMan); recovery 15.6.1 (24G90): `BaseSystem.dmg` `c9fff24b…`, `BaseSystem.img` `5214c56a…`. Полные SHA-256 RELEASE-архивов — `scripts/builder/dl/sha256.txt`.
- Recovery: `python3 fetch-macOS-v2.py --action download -b Mac-7BA5B2D9E42DDD94 -m 00000000000000000`; `--os-type latest` дал 15.6.1, `default` — 15.4.1; затем `dmg2img`.
- OpenCore на i440fx без патча падает в `CpuidPatches` (`#DE`, RVA `0x61F51`) из-за `CPUFrequency=0`: он ищет PIIX4 PM по устройству 7, а у QEMU это устройство 1. В `OpenCore.efi` заменены четыре константы адреса PIIX4 PMC: `0x3b000/0x3b002/0x3b080/0x3b040` → `0xb000/0xb002/0xb080/0xb040`. Признак успеха: «Timer address … from PMC PIIX4 ACPI», частота TSC около 2095 МГц, ядро XNU загружается. Скрипт патча — `scripts/builder/patch_opencore_i440.py`.
- Конфигурация OpenCore (финальная, прочитана на сборщике; копия — `scripts/builder/boottree/EFI/OC/config.plist`):
  - `Kernel → Add`: Lilu, VirtualSMC, WhateverGreen, VoodooPS2Controller и его плагины, MCEReporterDisabler (`MinKernel 21.0.0`);
  - `Kernel → Emulate → DummyPowerManagement=true` (готового `NullCPUPowerManagement.kext` не нашлось);
  - `Kernel → Quirks`: `DisableLinkeditJettison`, `ForceSecureBootScheme`, `ProvideCurrentCpuInfo`;
  - `Kernel → Force` для `IONetworkingFamily` — выключен (сеть работает нативно);
  - `NVRAM → Add`: `boot-args=keepsyms=1 -v`, `prev-lang:kbd=en-US:0`, `csr-active-config=0`, `run-efi-updater=No`;
  - `Misc → Boot`: `Timeout=30`, `PickerMode=External`, `HideAuxiliary=true` — для установки через консоль CloudCore образ собирается с `PickerMode=Builtin`: пикер `External` (OpenCanopy) синтетический ввод консоли не принимает 📄 (см. `references/from-scratch.md` §2);
  - `Misc → Security`: `SecureBootModel=Disabled`, `Vault=Optional`;
  - `PlatformInfo → Generic`: `iMac19,1`, `ROM` — MAC-адрес порта инстанса;
  - `ACPI → Add`: только `SSDT-EC.aml` (отдельный `SSDT-USBX.aml` давал `AE_ALREADY_EXISTS`); `ACPI → Patch` — 2 патча;
  - `UEFI → Quirks`: `ActivateHpetSupport`, `EnableVectorAcceleration`, `RequestBootVarRouting`; `UEFI → Output`: `ProvideConsoleGop=true`;
  - драйверы: `OpenCanopy.efi`, `OpenHfsPlus.efi`, `OpenRuntime.efi`, `ResetNvramEntry.efi`, `ToggleSipEntry.efi`.
- Сейчас в Glance два активных образа: `macos-opencore-boot-pkg-a8` (текущий, с пакетом 1.2 в корне раздела recovery) и `macos-opencore-boot-pkg-a5` (предыдущий). Сборщик `broker-vm-macos-builder` существует и выключен.

## 3. Инстанс и установка до Setup Assistant ✅

1. Флейвор `skyhost.vds-8` (4 vCPU / 8 ГБ / 70 ГБ), сеть `Internet-18`, группа безопасности `macos-vm` (22, 2222, 5900, 5901 и ICMP с IP офиса), ключевая пара `macos-vm`.
2. Загрузка recovery, проверка сети: `en0` — virtio legacy `1af4:1000`, адрес по DHCP. Затем `ifconfig en0 mtu 1400`.
3. Раздел под систему: `diskutil addPartition disk0s2 APFS MACOS 0`.
4. Установка: `"/Install macOS Sequoia.app/Contents/Resources/startosinstall" --agreetolicense --volume /Volumes/MACOS --nointeraction`. Установщик сам скачивает актуальную Sequoia (в пилоте — 15.8.4).
5. Перезагрузки: macOS на i440fx завершает перезагрузку ошибкой `ACPI: reset error 6` и зависает; после каждого `MACH Reboot` инстанс перезагружается через Nova `reboot HARD`.
6. Итог: меню OpenCore с записями `MACOS` и `Recovery 15.8.4 (dmg)`, загрузка до Setup Assistant.
7. Мышь в Setup Assistant работает при включённом `VoodooPS2Mouse` (относительный указатель PS/2).

Экран и ввод на этом этапе — `references/console.md`. Дальше — блокер клавиатуры: `references/known-issues.md`.

## 4. Установка с пакетом 1.2 ✅

Способ проверен установкой A8 и доводит до рабочей системы: Setup Assistant пропускается, пользователь `tester` создаётся с паролем, SSH отвечает по ключу.

### 4.1. Что в пакете

- Product archive с product id `com.broker.macos.admin-skipsetup` версии 1.2, неподписанный, лежит в корне раздела recovery (`/admin-skipsetup.pkg`) и встроен в образ `macos-opencore-boot-pkg-a8`. 📚 По источникам, component-пакет без product id `startosinstall` пропускает молча.
- Неподписанный пакет установщик принимает: `pkgutil --check-signature` показывает `Status: no signature`, `installer -showChoicesXML` отдаёт choice, `startosinstall` доводит установку до конца.
- `Scripts`: `kcpassword`, `authorized_keys`, `tester.plist`, `com.apple.loginwindow.plist`, `shadowhash.b64`.

### 4.2. Что пакет закрывает

- Пользователь `tester` (uid 501) через `dscl -f "$DS" localonly -create …` с атрибутами `UserShell`, `RealName`, `UniqueID`, `PrimaryGroupID`, `NFSHomeDirectory`.
- Пароль: `kcpassword` расшифровывается в памяти и задаётся через `dscl -f "$DS" localonly -passwd /Local/Default/Users/tester …`; `ShadowHashData` читается обратно.
- Группы `admin` и `com.apple.access_ssh`, `Users/tester/.ssh/authorized_keys`, `.skipbuddy`, `autoLoginUser`, `kcpassword`, `.AppleSetupDone`.
- `launchctl enable system/com.openssh.sshd` и firstboot-демон `/Library/LaunchDaemons/com.infra-stand-macos.firstboot.plist` + `/usr/local/sbin/manage-macos-firstboot.sh` (пароль, Remote Login, `kickstart` Screen Sharing).

### 4.3. Что пакет не закрывает

Делается вручную по `references/management.md`: `sshd_config`, переключение Screen Sharing, автологин (повтор `defaults write`), имена, время, IPv6, MTU, CLT, «лёгкость», обои, авто-выключение.

### 4.4. Команда установки, том Data, отчёт

```
"/Install macOS Sequoia.app/Contents/Resources/startosinstall" --agreetolicense --volume /Volumes/MACOS --nointeraction --installpackage /admin-skipsetup.pkg
```

Определение тома Data:

- В среде установки `$3` равен `/` — это среда установки, а не установленная система; писать в `$3` нельзя.
- Том Data определяется по группе томов APFS: `diskutil apfs listVolumeGroups -plist`; в группе с системным томом `MACOS` берётся том с ролью `Data` и его точка монтирования (при необходимости `diskutil mount`); проверяются запись, `Users` и база `private/var/db/dslocal/nodes/Default/users` (`root.plist`, `_securityagent.plist`).

Отчёт `postinstall` — образец `references/a8-postinstall-report.txt`: `$3`, `mount`, `diskutil list`, `diskutil apfs listVolumeGroups`, выбранные корни, коды возврата, обратное чтение, итог по пунктам. Доставка: `/var/log/install.log`, файл на томе Data, копия на раздел recovery, HTTP POST на сборщик (временно добавлялось правило группы безопасности, затем удалено).

### 4.5. Грабли

- `GeneratedUID` через `dscl -create` даёт `eDSPermissionError` — не нужен: группа `admin` обновляется через `GroupMembership` и GUID в `GroupMembers`.
- Прямая запись в `dslocal/users/tester.plist` и `launchd/disabled.plist` из `postinstall` — `Operation not permitted`; пароль задаётся через `dscl -passwd`, SSH — через `launchctl enable` и firstboot-демон.
- `autoLoginUser`, записанный из `postinstall`, после первой загрузки может отсутствовать; после SSH проверить и повторить `sudo defaults write /Library/Preferences/com.apple.loginwindow autoLoginUser -string tester`, перезагрузить — автологин проверен (`who` → `tester console`).
- `startosinstall` на i440fx завершает перезагрузку `MACH Reboot` с зависанием; после каждого — Nova `reboot HARD`.
- Сеть: после установки MTU 1500; для стабильного `scp` выставить `ifconfig en0 mtu 1400` и `networksetup -setMTU Ethernet 1400`; в recovery — `ifconfig en0 mtu 1400`.
- Первый SSH-вход после установки: очистить `known_hosts` (хешированные записи `ssh-keygen -R` не удаляет) и использовать `-o KexAlgorithms=ecdh-sha2-nistp256`.

### 4.6. Ограничения

- `kcpassword` — XOR-обфускация, пароль `tester` восстановим из пакета и образа. Пакет и образ `macos-opencore-boot-pkg-a8` не публиковать и не класть в репозиторий.
- `shadowhash.b64` в пакете 1.2 не используется: прямая запись хеша запрещена, пароль задаётся через `dscl -passwd`.
- `postinstall` выполняется в песочнице установщика пакетов на первой загрузке, `$3` = `/`.

### 4.7. Исходники пакета

Несекретные исходники пакета лежат в `scripts/pkg/`: `Distribution`, `PackageInfo`, `postinstall`, `manage-macos-firstboot.sh`, `com.infra-stand-macos.firstboot.plist`, `meta.json`, `README.md`. Секретные файлы пакета (`tester.plist`, `shadowhash.b64`, `kcpassword`, `authorized_keys`) в репозиторий не попадают. Сам пакет собирается на сборщике через `xar` и `bomutils`. Рекомендация для следующей версии пакета — повторять `defaults write autoLoginUser` в firstboot.

## 5. Чего нет в репозитории

- Пакета `admin-skipsetup.pkg`, образа `macos-opencore-boot-pkg-a8`, `kcpassword`, хеша пароля и `authorized_keys` — они содержат восстановимый пароль `tester` или ключ доступа и не публикуются.
- Есть в репозитории: `scripts/builder/` (сборка образа и конфигурация OpenCore), `scripts/console/` (драйвер консоли), `scripts/bridge/` (исходники установленного моста `macos`), `scripts/pkg/` (несекретные исходники пакета 1.2).
