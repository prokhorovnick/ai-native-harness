# Облачная фаза: стенды, OpenCode CLI и MCP

Дата: 2026-12-23. Отчёт по ходу; дополняется после каждого блока. Решения пользователя — `assumptions.md`, раздел 1.

## 1. Решения пользователя

- **Бюджет:** лимит не задаётся; минимальный флейвор, по одному стенду, стоимость фиксируется в отчёте.
- **Стенды после приёмки:** остаются; удалённую в фазе B ВМ `mcptest-vm-01` восстанавливать не нужно.
- **DNS:** зона `prokhorovnick.ru` (Timeweb Cloud). Домен делегирован на NS Timeweb — записи через API будут авторитетными.
- **Мобильный Safari:** симулятор iOS на macOS-стенде.
- **Ключи:** серверы — Serverspace (панель `ru`), домены — Timeweb Cloud; ключи раздельные.

## 2. Стенды

| Стенд | Статус | Адрес | Флейвор | Образ | Запущен |
|---|---|---|---|---|---|
| `aidi-vm-linux` | SHUTOFF | 31.57.19.251 | `skyhost.vds-2`: 2 vCPU, 2 ГБ, 40 ГБ | `Debian-13-amd64` | 14:43:02 UTC; приостановлен 20:35:33 UTC (не удалён) |
| `aidi-vm-windows` | SHUTOFF | 31.57.19.111 | `skyhost.vds-8`: 4 vCPU, 8 ГБ, 70 ГБ | `win11-iot-ltsc-2024-pe-aidi` | 17:18:43 UTC; выключен watchdog 18:24:13 UTC; включался на сборку Rust 08:02–08:13 UTC и выключен обратно |
| `aidi-vm-macos` (рабочий экземпляр) | SHUTOFF | 31.57.19.118 | `skyhost.vds-8`: 4 vCPU, 8 ГБ, 70 ГБ | `macos-opencore-boot-pkg-aidi2` | 23:46:14 UTC; авто-выключение по простою 07:39 UTC, пробуждение 07:47 UTC, выключен вручную 07:59 UTC |
| `aidi-ss-01` (Serverspace) | Active | 93.183.72.184 | 1 vCPU, 1 ГБ, 25 ГБ, 50 Мбит/с | `Ubuntu-24.04.4-X64` | 20:42:02 UTC |

Состояние обновляется скриптом `tests/cloud/stand_state.py` в `docs/processes/state/stands.json`. Существующие серверы пользователя (`IT office`, `broker-vm-*`) не используются.

## 3. Linux-стенд: что сделано

- Ключ SSH — вне `/tmp`: `~/.config/ai-native-secrets/aidi-vm-linux/id_ed25519` (0600, на томе `/data`).
- `user_data` (`tests/cloud/aidi-vm-linux-user-data.yaml`): SSH только по ключу, MTU 1400 и IPv4-only — в сети `Internet-18` MTU 1500 не проходит.
- Настройка (`tests/cloud/aidi-vm-linux-setup.sh`): swap 2 ГБ, Node.js 22.24.0, Gitea 28.5.0 на `127.0.0.1:3000`, OpenCode CLI 2.6.6, файлы `office-mcp` и реестра в раскладке образа (`/opt/office/bin/office-mcp`, `/opt/office/mcp/`).
- MCP-серверы по реестру `ai-native-deploy`: `openstack`, `gitea`, `ssh` установлены, настроены и проверены.

| Сервер | Инструментов | Проверка `office-mcp verify` | Подключение в OpenCode |
|---|---|---|---|
| `openstack` | 72, без `set_*` | 10 шагов, все пройдены | подключён, отключён, подключён снова |
| `gitea` | 28, без `*_write` | 10 шагов, все пройдены | то же |
| `ssh` | 16 | 10 шагов, все пройдены | то же |

Доказательства: `docs/processes/state/aidi-vm-linux-verify-{openstack,gitea,ssh,opencode}.json`.

## 4. Стоимость

| Ресурс | Параметры | Время | Использование | Итог |
|---|---|---|---|---|
| `aidi-vm-linux`, первая инстанция (id `a49fc87e…`) | 2 vCPU, 2 ГБ, 40 ГБ | 13:55:53–14:40:50 UTC, 44 мин 57 с | 0,75 vCPU·ч, 0,75 ГБ·ч ОЗУ, 30,0 ГБ·ч диска | удалена: приватный ключ утерян при очистке `/tmp` |
| `aidi-vm-linux`, текущая инстанция (id `c5f3aa54…`) | 2 vCPU, 2 ГБ, 40 ГБ | с 14:43:02 UTC | расход продолжается | остаётся по решению пользователя |
| `aidi-build-win` (id `436554bb…`) | 2 vCPU, 2 ГБ, 40 ГБ | 15:23:25–17:00:22 UTC, 1 ч 36 мин 57 с | 3,23 vCPU·ч, 3,23 ГБ·ч ОЗУ, 64,6 ГБ·ч диска | удалён вместе с ключевой парой и группой безопасности |
| `aidi-vm-windows`, инстанция 1 (id `e68f0a30…`) | 4 vCPU, 8 ГБ, 70 ГБ | 17:01:32–17:05:51 UTC, 4 мин 19 с | 0,29 vCPU·ч, 0,58 ГБ·ч ОЗУ, 5,0 ГБ·ч диска | удалена: WinPE не видел диск |
| `aidi-vm-windows`, инстанция 2 (id `07e999ab…`) | 4 vCPU, 8 ГБ, 70 ГБ | 17:07:32–17:16:50 UTC, 9 мин 18 с | 0,62 vCPU·ч, 1,24 ГБ·ч ОЗУ, 10,9 ГБ·ч диска | удалена: разметка диска не помещалась |
| `aidi-vm-windows`, текущая инстанция (id `86ebab26…`) | 4 vCPU, 8 ГБ, 70 ГБ | с 17:18:43 UTC; 18:24:13 UTC `SHUTOFF`; 08:02–08:13 UTC (Rust); 14:07–14:22 UTC (RDP-проверка) и 15:05–15:12 UTC (MCP-проверка) 2026-12-24 | 1 ч 05 мин 30 с + ~11 мин + ~15 мин + ~7 мин | выключен watchdog и вручную после работ; не удалён |
| `aidi-vm-macos`, негодный экземпляр (id `40748a68…`) | 4 vCPU, 8 ГБ, 70 ГБ | 18:30:53–22:31:41 UTC (4 ч 00 мин 48 с) | 16,05 vCPU·ч, 32,1 ГБ·ч ОЗУ, 280,9 ГБ·ч диска | удалён: не дошёл до SSH (Setup Assistant) из-за неверного формата пакета |
| `aidi-vm-macos`, экземпляр 2 (id `1af20cd8…`) | 4 vCPU, 8 ГБ, 70 ГБ | 22:33:03–23:44:42 UTC (1 ч 11 мин 39 с) | 4,78 vCPU·ч, 9,56 ГБ·ч ОЗУ, 83,6 ГБ·ч диска | удалён: пакет xar с gzip-сжатием не применился |
| `aidi-vm-macos`, рабочий экземпляр (id `c58a5826…`) | 4 vCPU, 8 ГБ, 70 ГБ | 23:46:14 UTC–07:39 UTC, 07:47–07:59 UTC, 09:01–11:13 UTC и 11:24–13:13 UTC 2026-12-24 (≈12 ч 10 мин), затем `SHUTOFF` | ≈48,7 vCPU·ч, ≈97,4 ГБ·ч ОЗУ, ≈852 ГБ·ч диска | SSH, автологин, OpenCode CLI 2.6.6, VNC, Safari 18.6, CLT + Rust 1.100.1, Apple ID (xcodes+2FA), Xcode 16.4, iOS SDK 18.5, рантайм iOS 18.6; симулятор iOS загрузился за ~100 мин, Safari в симуляторе проверен; авто-выключение подтверждено |
| `aidi-vm-linux` (id `c5f3aa54…`) | 2 vCPU, 2 ГБ, 40 ГБ | 14:43:02–20:35:33 UTC (5 ч 52 мин 31 с), затем `SHUTOFF` | 11,75 vCPU·ч, 11,75 ГБ·ч ОЗУ, 234,2 ГБ·ч диска | временно приостановлен, не удалён |
| `aidi-vm-linux` (id `c5f3aa54…`), сессия кейса 8 и Android | 2 vCPU, 2 ГБ, 40 ГБ | 2026-12-24 08:42–08:59 UTC (≈17 мин), затем `SHUTOFF` | ≈0,57 vCPU·ч, ≈0,57 ГБ·ч ОЗУ, ≈11,3 ГБ·ч диска | Docker + образы OpenChamber, Android SDK/NDK, Rust Android-сборка; не удалён |
| `aidi-vm-linux` (id `c5f3aa54…`), сессия redroid | 2 vCPU, 2 ГБ, 40 ГБ | 2026-12-24 13:54–14:06 UTC (≈12 мин), затем `SHUTOFF` | ≈0,40 vCPU·ч, ≈0,40 ГБ·ч ОЗУ, ≈8,0 ГБ·ч диска | redroid 13 x86_64, binder_linux, Android SDK/NDK; контейнер остановлен; не удалён |
| `aidi-vm-linux` (id `c5f3aa54…`), проверка автозапуска Android | 2 vCPU, 2 ГБ, 40 ГБ | 2026-12-24 14:49–14:53 UTC (≈4 мин), затем `SHUTOFF` | ≈0,13 vCPU·ч, ≈0,13 ГБ·ч ОЗУ, ≈2,7 ГБ·ч диска | cold reboot: binder/udev/tmpfiles + redroid.service, sys.boot_completed=1, Rust HTTP 200; не удалён |
| `aidi-ss-01` (Serverspace, id `l16s1387600`) | 1 vCPU, 1 ГБ, 25 ГБ, 50 Мбит/с | с 20:42:02 UTC | 630,17 ₽/мес по `ss.py price`; тарификация Serverspace — 10 мин | остаётся; отдельная новая ВМ, другие ВМ аккаунта не менялись |

`aidi-vm-windows` выключился сам в 18:24:13 UTC: сработал watchdog простоя (`idle_minutes: 30`; точное время последней активности по журналу на стенде проверить после следующего включения). Это подтверждает штатное авто-выключение по ранбуку без ручной остановки. Стенд не удалялся и остаётся в облаке в состоянии `SHUTOFF`. `aidi-vm-linux` приостановлен 20:35:33 UTC (не удалён) после завершения проверок MCP, чтобы одновременно активными были не больше двух ВМ; активны `aidi-vm-macos` и `aidi-ss-01`. Сборщик `aidi-build-win` был временным и удалён после загрузки образа.

Тариф в рублях через API CloudCore не получен; публичный прайс не содержит точных конфигураций этих флейворов. В таблице зафиксированы время и объём использования; сумма списаний не подтверждена. На Serverspace выполнялись только операции чтения, платные ресурсы не создавались.

## 5. Windows-стенд: подготовка образа

Новый PE-образ `win11-iot-ltsc-2024-pe-aidi` собран на базе существующего `win11-iot-ltsc-2024-pe`: заменены ответный payload (новые секреты стенда, ключ, адрес офиса), адрес сервера установки и разметка диска. Установочный `install.wim` — из официального ISO Microsoft (Windows 11 IoT Enterprise LTSC 2024 Evaluation, SHA-256 совпал с документированным). ISO с archive.org и bobpony не прошёл проверку SHA-256: размер совпал, хеш нет, пробы трёх чанков совпали с обоими зеркалами.

Что найдено и исправлено по ходу:

- **Скрипт загрузки ISO** (`download_iso.py`) читал ответ зеркала целиком в память: на сборщике с 2 ГБ ОЗУ процесс убил OOM. Теперь ответ читается блоками не больше чанка и проверяется статус 206.
- **Шина диска.** Без свойства `hw_disk_bus=sata` диск подключается как virtio, и WinPE его не видит («There are no fixed disks to show»). Свойство добавлено образу; `create_server.py` проверяет его до создания стенда.
- **Размер раздела.** В `run.cmd` PE-образа задан размер 69 632 МБ при свободных 69 630 МБ — раздел не создавался. Теперь раздел создаётся на всё свободное место.
- **Повторное создание.** `create_server.py` считал удалённый сервер существующим и не создавал новый с тем же именем; теперь удалённые игнорируются.
- **Сервер установки.** В репозитории его не было: написан `tests/cloud/winpe_server.py` (отдаёт `install.wim` и `Specialize.xml`, принимает журналы и шаги WinPE). Он работает на Linux-стенде; группа безопасности стенда открывает порт 8000 только для адреса Windows-стенда.

## 6. Windows-стенд: загрузка и проверка

- **Загрузка:** WinPE завершил `apply → bcdboot → done` в 17:29:57 UTC. Загрузилась Windows 11 IoT Enterprise LTSC Evaluation (build 26100, компьютер `AIDI-VM-WIN`), `tester` вошёл в консольный сеанс. `C:\OEM\PROVISION_DONE.txt` записан в 17:52:00 UTC.
- **SSH и файлы:** вход `tester` по ключу и передача файлов через SCP прошли. **Автозапуск Windows-MCP после перезагрузки проверен 2026-12-24:** после восстановления `AutoAdminLogon=1`, `ForceAutoLogon=1` и `DefaultPassword` автологин `tester` в консоль работает; задача `windows-mcp-server` Running (At logon), порт 8000 слушает, MCP `initialize` (windows-mcp 4.2.11, protocol 2025-06-18), `tools/list` (21 инструмент) и вызов `PowerShell` (`10.0.26100.0`, Status Code 0) отвечают; доказательство — [`state/windows-mcp-after-rdp.json`](state/windows-mcp-after-rdp.json). **RDP-вход подтверждён 2026-12-24:** RDP-сервер (`fDenyTSConnections=0`, `UserAuthentication=1`, `SecurityLayer=2`, порт 3389) принял внешний клиент FreeRDP 3.33.1 с `aidi-ss-01` (93.183.72.184; временное правило SG tcp 3389 удалено после проверки); после временного отключения автологина и `logoff` консольной сессии получен активный сеанс `rdp-tcp#0 tester ID 4 Active`, событие Security `4624` `LogonType=10` `user=tester` `ip=93.183.72.184`; `explorer`/`rdpclip` работают в сессии 4; скриншот RDP-рабочего стола — [`state/windows-rdp-desktop.png`](state/windows-rdp-desktop.png), доказательство — [`state/windows-rdp.json`](state/windows-rdp.json). Автологин восстановлен (`AutoAdminLogon=1`, `ForceAutoLogon=1`), Windows перезагружен, консольная сессия `tester` снова Active. SMB2 работает на госте: `\\127.0.0.1\C$\OEM\PROVISION_DONE.txt` доступен. Из сети порт 445 недоступен; в правилах стенда он не открыт.
- **Windows-MCP:** пакет `windows-mcp==0.9.1` установлен, сервер представляется как `windows-mcp 4.2.11` в MCP `initialize`. Проверка `office-mcp verify windows` на самом стенде: **10/10**, 21 инструмент, `PowerShell Get-Date` с кодом 0, ошибка валидации при отсутствии обязательного аргумента, HTTP 401 при неверном токене, новый сеанс с тем же списком инструментов и повторной операцией. Исправлены список разрешённых адресов (добавлен IPv4 loopback), ожидание порта и классификация ошибок: отказ транспорта больше не засчитывается как ожидаемая ошибка HTTP-проверки. Реестр и `office-mcp` — `ai-native-deploy` `6e4ac11`, `db460eb`.
- **OpenCode CLI 2.6.6:** установлен и запущен на Windows; проектный MCP `windows` прошёл `connected → disabled → connected` без перезапуска OpenCode. Вызов инструмента по MCP проверялся через `office-mcp`, отдельно от проверки подключения в OpenCode. Ключ берётся из файла секретов и не записывается в `opencode.json`.
- **Рабочий стол:** `App` запустил Блокнот, `Screenshot` показал его окно (1024×768). На рабочем столе отображается `Windows License is expired`; это ограничение текущего Evaluation-образа, долгосрочная эксплуатация не подтверждена.

Доказательства: [`aidi-vm-windows-verify-windows.json`](state/aidi-vm-windows-verify-windows.json) и [`aidi-vm-windows-verify-opencode.json`](state/aidi-vm-windows-verify-opencode.json). Готовность по полному ранбуку ещё не подтверждена: остаются интерактивный вход RDP и цикл автоматического выключения и запуска.

## 6a. macOS-стенд: развёртывание и блокеры

Создан `aidi-vm-macos` (id `40748a68-6375-46fe-a0ef-f9579a7724a4`, IP 31.57.19.65) с образом `macos-opencore-boot-pkg-a8-builtin` (в образе текстовый пикер OpenCore `PickerMode=Builtin`; `a8` собран с `PickerMode=External` и для установки через консоль CloudCore не подходит). Ключевая пара и группа безопасности `aidi-vm-macos`: порты 22, 2222, 5900, 5901 и ICMP только с 31.57.19.243/32.

Ход установки: образ — только recovery (2,7 ГБ HFS+), не готовый macOS. В recovery клавиатура через консоль CloudCore работает; открыт Terminal, выполнен `ifconfig en0 mtu 1400`, `diskutil addPartition disk0s2 APFS MACOS 0` (создан APFS-контейнер + том MACOS). Встроенный в образ пакет `admin-skipsetup.pkg` содержал старый SSH-ключ и старый пароль `tester`; восстановить потерянный приватный ключ нельзя. Новый пакет собран из исходников `scripts/pkg/` с публичным ключом `aidi-vm-macos` и новым паролем стенда (секреты — только в `~/.config/manage-macos/secrets.json`, 0600), доставлен в recovery по временному HTTP (правило группы `aidi-vm-linux` на 8080 для 31.57.19.65 и сервер на стенде затем удалены).

`startosinstall --agreetolicense --volume /Volumes/MACOS --nointeraction --installpackage /tmp/admin-skipsetup.pkg` прошёл подготовку (проверка целостности заняла ~30 минут), завершился `MACH Reboot` в 19:40 UTC. Жёсткая перезагрузка Nova `reboot HARD` выполнена (дефект `cc.py power hard-reboot` — слал устаревшее `os-reboot`; исправлено на `reboot` в `ccdffc6`, тест добавлен). Установка шла до 20:10, но на «Less than a minute remaining» зависла; после `reboot HARD` в 20:27 установщик перезапустил этап установки (в 20:29 — 29 минут, в 20:58 — «Less than a minute remaining»). После 27 минут на финале в 21:26 сделана жёсткая перезагрузка, затем повторно в 21:37 (~`reboot_started_hard`) и в 21:47 после `MACH Reboot`. Система загрузилась (Darwin 24.6.0), но в 21:59 пришла в **Setup Assistant** («Select Your Country or Region»): пользователь `tester` и SSH не созданы — новый `admin-skipsetup.pkg` не отработал (стадия postinstall не применила пакет; лог проверить в recovery). Клавиатура через консоль CloudCore в Setup Assistant не работает (известный блокер). 22:03–22:05 — загрузка в `macOS Base System` через OpenCore; выяснено, что `Scripts` нашего пакета был упакован в `newc` вместо оригинального `odc`, а пакет передавался из `/tmp`; затем выяснилось, что оригинальный `xar` не сжат (`application/octet-stream`), а наш был `application/x-gzip`. Итоговый пакет: `xar --compression none`, `Scripts` в `odc`, 10237 байт (`28617016…`), файл `/admin-skipsetup.pkg` в корне recovery образа `macos-opencore-boot-pkg-aidi2` (id `7efbe660…`, 933 МБ). Экземпляр `1af20cd8…` заменён рабочим `aidi-vm-macos` (id `c58a5826-c7b6-4aa8-a52d-f3333629ee1d`, IP 31.57.19.118) в 23:46 UTC; во второй стадии пакет отработал и после двух `reboot HARD` система загрузилась: пользователь `tester`, Setup Assistant пропущен, SSH по ключу открыт, автологин `tester console` после перезагрузки. `sw_vers` → macOS 15.8.5 (24H350); MTU 1400, IPv6 off; `opencode --version` → `opencode v2.6.6` (`/usr/local/bin/opencode`); VNC-порт 5900 открыт. **Xcode/симулятор iOS (обновлено 2026-12-24):** Apple ID вход выполнен через `xcodes` 2.2.1 с 2FA (логин/пароль — `APPLE_ID`/`APPLE_ID_PASSWORD` в `environment.json`; 2FA не сохранялся); установлены Xcode 16.4 (16F6), SDK `iphoneos18.5`/`iphonesimulator18.5`, рантайм `iOS 18.6 (22G86)`. **Первая загрузка симулятора на `aidi-vm-macos` заняла ~100 минут** (Apple logo с прогрессом до ~99%; процесс не прерывали; после загрузки `iPhone 16 Plus`, iOS 18.6) — это первый сеанс, не блокер. После загрузки мобильный Safari проверил `http://aidi.prokhorovnick.ru/` (заголовок «Стенд aidi») и `/system/` (заголовок «Информационная система aidi», заказы из PostgreSQL, уведомления из брокера); доказательства — [`state/ios-safari.json`](state/ios-safari.json), [`state/ios-safari-home.png`](state/ios-safari-home.png), [`state/ios-safari-system.png`](state/ios-safari-system.png). Rust-бинарник `x86_64-apple-ios` выполнен в симуляторе через `xcrun simctl spawn booted` → HTTP 200 OK (`aidi-health-cpp`). Xcode/iOS-сборки подтверждены (`state/macos-xcode.json`, `state/macos-rust.json`). **Safari на macOS проверен отдельно** (это Safari на macOS, не симулятор iOS): 2026-12-24 07:49 UTC `safaridriver --enable` (rc=0), WebDriver-сессия `272D9FF5-…` открыла `http://aidi.prokhorovnick.ru/`, title «Стенд aidi», URL совпал, в DOM есть «Стенд aidi», UA `Version/18.6 Safari/605.1.15`; доказательство — `state/macos-safari.json`. Скриншот WebDriver чёрный (консольный дисплей заблокирован), DOM-проверка пройдена. Авто-выключение установлено (`/Library/LaunchDaemons/com.manage-macos.idle-shutdown.plist`, `idle_minutes: 30`, `cpu_threshold_percent: 70`, `grace_seconds: 60`, скрипт `/usr/local/sbin/manage-macos-idle-shutdown.sh`): исправлен дефект — вместо `nohup sleep` в фоне ожидание grace вынесено в отдельные запуски LaunchDaemon по файлу состояния; сокращённая проверка (`idle_minutes: 1`, `grace_seconds: 30`) в 10:35:57 (+0300) запланировала выключение, в 10:36:58 истёк grace, в 07:39 UTC стенд стал `SHUTOFF`; затем включён обратно (07:47 UTC ACTIVE), конфиг возвращён на 30/70/60, файл состояния очищен. MCP-серверы на macOS не настраивались (сервисы-цели отсутствуют); OpenCode CLI 2.6.6 проверен версией и находится в `/usr/local/bin/opencode`.

Блокеры macOS-ветки:
- **Xcode и симулятор iOS:** закрыто 2026-12-24 — Apple ID вход через `xcodes` + 2FA, Xcode 16.4 и рантайм iOS 18.6 установлены, первая загрузка симулятора ~100 мин, Safari и Rust `simctl spawn` проверены (см. выше). Решение пользователя 2026-12-24: Apple ID и полный Xcode входят в каждый macOS-стенд (`decision-macos-xcode-appleid.md`).
- **SSH-ключ и пароль в образе:** старые секреты встроенного пакета непригодны; использован новый пакет. Это задокументировано выше.

## 6b. DNS: `aidi.prokhorovnick.ru`

Токен Timeweb Cloud (728 байт) и GitHub (93 байта) после инцидента с `/tmp` восстановлены: сохранены в постоянное хранилище `~/.config/openchamber/environment.json` (`user.secrets`, 0600) новым скриптом `skills/office/office-secrets/scripts/save-env-secret.mjs`; чтение — `office-key.mjs` (ключ `REGISTRAR_TOKEN`, `GIT_TOKEN`). Скрипт делает атомарную запись с fsync, сохраняет остальные ключи, проверяет обратное чтение и не печатает значение; тесты `tests/test_save_env_secret.py`, `tests/test_timeweb_dns.py`. Скиллы `office-secrets`, `infra-domains`, `infra-cloudcore`, `infra-serverspace` обновлены правилом: глобальные секреты — только в `environment.json`, не в `/tmp`. Коммит `25ff7fd`, тег `v2026-12-23-env-secrets`.

Через `office-key --key REGISTRAR_TOKEN` и `tests/cloud/timeweb_dns.py`:
- поддомен `aidi.prokhorovnick.ru` создан в Timeweb Cloud (id 26592927), A-запись id 100104365 (TTL 600) создана и подтверждена чтением API (`a_record_ok: true`); доказательство — `state/timeweb-dns.json`;
- 21:35 UTC A-запись переключена на `93.183.72.184` (отдельная ВМ `aidi-ss-01`, кейс 1); API Timeweb подтверждает новое значение (`a_record_ok: true`); Google и Cloudflare DoH на 22:44 UTC уже отдают `93.183.72.184`, `curl http://aidi.prokhorovnick.ru/api/health` → 200. Прямой UDP/TCP-запрос к авторитетным NS Timeweb из сети CloudCore не проходит (таймаут). Запись создана только в зоне `prokhorovnick.ru`.
- Кейс 1 (веб-приложение с бэкендом) развёрнут на `aidi-ss-01`; после кейса 4 приложение разделено на `aidi-frontend` и `aidi-health`; источник — `cases/case-1-web/server.py` (исходный монолит), `cases/case-4-split/`; HTTP-проверка снаружи `http://aidi.prokhorovnick.ru/api/health` → 200 (`aidi-health-cpp`), `GET /` → «Стенд aidi».

## 6b2. Приёмочные кейсы 1–9

| Кейс | Статус | Факт / отчёт |
|---|---|---|
| 1. Веб-приложение на поддомене | выполнен | `aidi.prokhorovnick.ru`, `aidi-ss-01`, 200 `/api/health`; `case-1-report.md` |
| 2. Rust-клиент на платформах | выполнен (сборка 5 из 5, запуск 5 из 5) | Linux/Ubuntu, macOS 15.8.5 и Windows 11 — HTTP 200 OK; Android `aarch64`/`x86_64-linux-android` собраны с NDK r27c, `x86_64-linux-android` запущен в redroid 13 x86_64 → HTTP 200 OK, Settings-скриншот (`state/android-redroid.json`); автозапуск binder/redroid после холодной перезагрузки проверен (`state/android-redroid-reboot.json`); iOS `aarch64`/`x86_64-apple-ios` собраны, `x86_64-apple-ios` запущен в симуляторе iOS 18.6 через `simctl spawn` → HTTP 200 OK; реальные устройства и arm64 в redroid не проверялись; `case-2-report.md` |
| 3. Информационная система, 2–3 бэкенда, брокер, Safari | выполнен | `aidi-orders` (PostgreSQL + Redis-кэш) + `aidi-notify` + Redis Streams + nginx, событие `order.created` проверено; Safari 18.6 на macOS и мобильный Safari в симуляторе iOS 18.6 (iPhone 16 Plus) проверили `/` и `/system/` (`state/ios-safari.json` + PNG); Android-запуск/реальное iOS-устройство вне проверки; `case-3-report.md` |
| 4. Вывести сервис и разделить на два микросервиса | выполнен | `aidi-web` отключён; `aidi-frontend` и `aidi-health`; `case-4-report.md` |
| 5. Кэширование в микросервисе | выполнен | Redis-кэш в `aidi-orders` (MISS → HIT → инвалидация); `case-5-report.md` |
| 6. Clarification loop, tools, приложения, СУБД/MQ | выполнен | clarification и `assumptions.md`; OpenCode/MCP на Linux/Windows, OpenCode на macOS; приложения на `aidi-ss-01`, PostgreSQL 16 как СУБД и Redis Streams как MQ проверены; Xcode 16.4/рантайм iOS 18.6 установлены, первая загрузка симулятора ~100 мин, мобильный Safari и `simctl spawn` проверены; `case-6-report.md` |
| 7. Изменить харнесс и опубликовать | выполнен | `25ff7fd`, `6d04a8f`, `025825f`, `ccdffc6` и отчёты в `origin/main`; `case-7-report.md` |
| 8. Добавить/удалить Node.js в сборке OpenChamber (meta) | выполнен (с оговоркой) | на `aidi-vm-linux` установлен Docker, склонирован `ai-native-deploy`, собран образ с добавленным Node v22.24.0 (`/opt/case8-node`), затем Dockerfile возвращён и образ пересобран: добавленный слой удалён; базовый образ OpenChamber уже содержит Node v26.15.1, поэтому `node` остаётся базовым — зафиксировано в `case-8-report.md` |
| 9. Рефакторинг бэкенда на C++ | частично | `aidi-health` переписан и развёрнут на C++17 (`aidi-health-cpp`); остальные сервисы на Python; `case-9-report.md` |

## 6c. Serverspace: реальная проверка `ss.py`

По ключу `SERVERSPACE_TOKEN` из `environment.json` (через `office-key`) проверены `project`, `servers`, `locations`, `images`, `ssh-keys`, `price`: проект Active, баланс 1073,15 ₽ (на чтение, не тратился), существующие чужие ВМ `kz-llm-primary`, `nj3-llm-front` не изменялись. Минимальная конфигурация 1 vCPU / 1 ГБ / 25 ГБ / 50 Мбит/с в локации `ds1` — 630,17 ₽/мес; `price` для других локаций: `br`/`ca`/`nj3` 630,17, `ix1` 766,55, `uae` 3404,57, `uz` 2290,17.

Создана отдельная новая ВМ `aidi-ss-01` (id `l16s1387600`, 93.183.72.184, Ubuntu 24.04.4, локация `ds1`, 1 vCPU, 1 ГБ, 25 ГБ, 50 Мбит/с, ключ `aidi-vm-serverspace` id 59073), SSH по ключу работает (`hostname` → `aidi-ss-01`, `uname -r` → `6.8.0-124-generic`), питание off/on проверено (после `on` состояние `Active`, SSH восстановился). Найдены и исправлены два дефекта `ss.py`: том в теле создания должен называться `boot` (иначе HTTP 400 «System volume not found»), а ответы `/servers/{id}` и `/tasks/{id}` приходят обёрнутыми в `{server: …}`/`{task: …}` (иначе ожидание задачи и карточка сервера возвращали пустые поля); тесты `test_ss` обновлены и проходят. ВМ оставлена (не удалялась).

## 7. Инцидент 14:20: очистка `/tmp`

`/tmp` — tmpfs, в 14:20 он очищен. Потеряно: приватный ключ стенда, токены GitHub и Timeweb, результаты триггерных прогонов, клон `ai-native-deploy`, скрипты настройки.

Восстановлено:

- ключ стенда — в `~/.config/ai-native-secrets` (на `/data`), стенд пересоздан с новым ключом;
- клон `ai-native-deploy` — в `~/.local/share/ai-native-deploy`;
- состояние стенда и результаты проверок — в `docs/processes/state/`;
- наблюдённый базовый результат триггеров — `docs/processes/state/triggers-baseline.json`.

Правило: рабочее состояние хранится только в репозитории и в `~/.config`; `/tmp` — для временных файлов. Результаты триггерных прогонов пишутся в `docs/processes/triggers/`.

При восстановлении найден и исправлен дефект `cc.py`: удалённый сервер (статус `DELETED`) остаётся в списке Nova и блокирует повторное создание сервера с тем же именем. Теперь `find_by_name` игнорирует удалённые; проверено на CloudCore.

Правило после инцидента: глобальные секреты хранятся только в `~/.config/openchamber/environment.json` (0600) через `save-env-secret.mjs`; `/tmp` для секретов не используется; чтение — через `office-key.mjs` с маскированием. Скиллы закрепляют это правило (`25ff7fd`).

## 8. Дальше

1. `aidi.prokhorovnick.ru` подтверждён Google и Cloudflare DoH (прямой UDP/TCP-запрос к NS Timeweb из сети CloudCore не проходит).
2. Windows RDP-вход остаётся непроверенным (подтверждён только TLS/NLA); цикл включения/выключения для сборки Rust выполнен 2026-12-24.
3. Xcode 16.4, рантайм iOS 18.6 и симулятор iOS на `aidi-vm-macos` проверены: первая загрузка заняла ~100 мин (не прерывать), мобильный Safari и Rust `simctl spawn` работают. Safari на macOS проверен отдельно.
4. Android SDK/NDK установлены на `aidi-vm-linux`, Rust-клиент под `aarch64-linux-android` собран; запуск на Android/эмуляторе не проверен — нужен KVM-стенд или физическое Android-устройство (на текущем стенде `/dev/kvm` и `vmx/svm` отсутствуют).
