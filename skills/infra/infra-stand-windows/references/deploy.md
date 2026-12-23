# Развёртывание лёгкой Windows 11 на сервере *-vm-windows

Универсальная инструкция под CloudCore (RocketCloud, OpenStack): отдельный сервер `<product>-vm-windows`
с Windows 11 IoT Enterprise LTSC 2024 для тестирования приложений, с управлением через MCP `windows`
в OpenCode офиса и авто-выключением после 30 минут простоя.

Проверено: `broker-vm-windows` (flavor `skyhost.vds-8`, 4 vCPU / 8 ГБ / 70 ГБ, сеть `Internet-18`),
Windows 11 IoT Enterprise LTSC 2024 build 26100.1742, декабрь 2026.

## Что получится

- Сервер `<product>-vm-windows` в OpenStack: Windows 11 IoT Enterprise LTSC 2024, автологин `tester`,
  RDP (3389), OpenSSH только по ключу (22), Windows-MCP 0.9.1 на 8000, watchdog авто-выключения (30 минут простоя).
- Загрузочный образ в Glance: `win11-iot-ltsc-2024-pe` (qcow2, WinPE с `curl.exe`, `run.cmd`, `winpeshl.ini`,
  `startnet.cmd`, payload `OEM` и `autounattend.xml`). Он используется как `imageRef` сервера.
- Временный HTTP-сервер с `install.wim` (4 334 322 774 байт) — только на время установки; в Glance не загружается.
- В OpenCode офиса — MCP `windows` (мост на Node, 25 инструментов): `vm_status`, `vm_start`, `vm_stop`, `vm_keepalive`
  и 21 инструмент Windows-MCP; любой инструмент Windows-MCP сам включает машину. Таймаут вызова моста — 3 минуты
  (`tool_timeout_ms` = 180000, жёсткий предел), подключения — 8 секунд (`connect_timeout_ms` = 8000); список
  инструментов — из кэша `tools-cache.json`.
- Конфиг и секреты: `~/.config/infra-stand-windows/` (`secrets.json` 0600, `config.json` 0600, `id_ed25519`),
  мост: `~/.local/share/infra-stand-windows/bridge/`. Всё это на томе `/data` офиса и переживает пересоздание контейнера.

## Почему так

- **Лёгкая Windows 11 — официальная Windows 11 IoT Enterprise LTSC 2024** (build 26100.1742): без Store,
  Edge и потребительских приложений; TPM, Secure Boot и UEFI необязательны (ставится на legacy BIOS/MBR);
  неактивированная работает без ограничения срока (водяной знак — норма, лицензию не учитываем).
  Альтернативы: Enterprise LTSC 2024 (то же, но UEFI/TPM обязательны), Tiny11 (сборка ntdev — только
  одноразовые ВМ, ломает обновления), Evaluation ISO Microsoft (90 дней, потом истекает).
- **Ограничения CloudCore, из-за которых старый путь не работает:**
  - Cinder сломан: создание тома (`rbd1` и `__DEFAULT__`) сразу уходит в `error` → схема «root-том + CD-ROM из томов» нерабочая.
  - Nova отклоняет `destination_type=local` + `source_type=image` для диска («Mapping image to local is not supported»);
    BDM с CD-ROM `destination_type=local` API принимает, но инстанс не загружается; `imageRef` с ISO монтируется
    как CD-ROM без жёсткого диска; локальный blank-диск ограничен `ephemeral_gb=0` у всех flavor.
  - Glance: прямой `PUT /v2/images/{id}/file` для образов больше ~1,5–2 ГБ даёт 504 от nginx примерно через 120 с
    (1 ГБ — ~64 с); `web-download` import завис после удаления образа во время `importing` (нужен администратор облака).
- **Рабочий путь — PE-образ:** в Glance загружается небольшой qcow2 `win11-iot-ltsc-2024-pe` (MBR + активный
  NTFS-раздел SYSTEM с GRUB2 → `ntldr /bootmgr` → модифицированный `boot.wim` index 2 «Windows Setup»). Образ
  грузится в Glance ~35 с и ставится серверу как `imageRef`. Внутри WinPE лежат `curl.exe` (из `install.wim`),
  `run.cmd`, `winpeshl.ini`, `startnet.cmd`, payload `OEM` и `unattend.xml`.
  WinPE по HTTP скачивает `install.wim`, размечает диск (SYSTEM 2 ГБ + Windows 68 ГБ), применяет
  `DISM /Apply-Image /Index:2`, копирует `C:\OEM` и `unattend.xml`, делает `bcdboot C:\Windows /s S: /f BIOS`,
  перезагружается; дальше specialize/OOBE, автологин `tester`, `FirstLogonCommands` → `provision.ps1`.
- **Сеть:** у WinPE нет драйвера e1000 (82540EM) — нужен `hw_vif_model=e1000e` (82574L); у Windows 11 драйвер
  e1000e встроен. Firmware — legacy BIOS, диск — IDE.
- Windows-MCP работает в интерактивном сеансе пользователя (нужен рабочий стол) → включён автологин
  `tester`, задача `windows-mcp-server` поднимает сервер при входе. Блокировка экрана снята.
- Авто-выключение: задача `IdleShutdown` раз в минуту в сеансе `tester` считает простой
  (GetLastInputInfo, RDP 3389, MCP 8000, CPU ≥ 15%, файл keepalive) и после 30 минут делает
  `shutdown /s /t 60` (активность вернулась — `shutdown /a`). В OpenStack машина становится SHUTOFF
  и не тарифицируется; будит её мост через Nova `os-start`.
- Мост (а не прямой remote-MCP) нужен потому, что машина чаще выключена: он всегда доступен OpenCode,
  сам включает машину и ждёт Windows-MCP, а список инструментов держит в кэше (`~/.config/infra-stand-windows/tools-cache.json`,
  при отсутствии — минимальный fallback-список). Фактическое поведение моста:
  - **3 минуты на вызов** (`tool_timeout_ms` по умолчанию 180000; значение больше 180000 обрезается до 3 минут),
    подключение — 8 секунд (`connect_timeout_ms` = 8000, старый `connect_timeout_seconds` тоже понимается).
  - **Одна MCP-сессия на вызов**, HTTP-заголовок `Connection: close`: между вызовами открытого соединения
    к порту 8000 нет, поэтому watchdog авто-выключения не считает простой активным. Готовность проверяется
    по TCP, список инструментов отдаётся из кэша без открытия MCP-сессии.
  - **Длинные команды PowerShell** (длиннее `long_command_threshold` = 800 символов) пишутся чанками во временный
    файл `C:\ProgramData\infra-stand-windows\bridge-tmp-*.ps1` через `FileSystem`, выполняются через обёртку и всегда
    удаляются после вызова.
  - **Лог моста** (stderr): начало/конец вызова, имя инструмента, длина команды (`cmd_len`), состояние машины
    до/после (`vm_before`/`vm_after`) и длительность (`duration_ms`), а также длинные команды и ошибки.
  - **Обрыв из-за выключения машины:** мост следит за состоянием VM во время вызова, прерывает его и возвращает
    понятную ошибку `windows tool "<имя>" failed: VM ... shut down during the call` (аналогично `vm_keepalive`).

## Шаги развёртывания

Все скрипты — в `scripts/` этого скилла. Переменные: `<product>` (например `broker`), `<office_ip>`
(публичный IP сервера офиса, например `31.57.19.181`), `<network>` (сеть с публичным IPv4, например
`Internet-18`), `<flavor>` (≥ 4 vCPU / 8 ГБ, например `skyhost.vds-8`), `<idle_minutes>` = 30,
`<wim_url>` — URL временного HTTP-сервера с `install.wim`.

0. **Условия.** Проект CloudCore с квотой на 4+ vCPU и 8 ГБ RAM. Сеть с публичным IPv4. IP сервера офиса.
   Секрет OpenStack (`os_username` вида `rcloud-<uuid>`, `os_password`, `os_project_id`, `os_auth_url`,
   `os_region`) есть в офисе без вопросов заказчику: пароль — в хранилище офиса механизмом `office-key`
   (скилл `office-secrets`, ключ `OS_PASSWORD`) и в служебном хранилище `~/.config/infra-stand-windows/secrets.json` (0600).
   Нет нигде: в интерактивной сессии — запросить карточкой `openchamber_secret` (`office-secrets`) и записать
   в файл внутри команды `secret.run` (значение не печатать); в автономной без карточек — зафиксировать блокер
   в отчёте. Напрямую из `~/.config/openchamber/**` и `opencode.db` секреты не читать.
1. **Секреты и ключ.** В `~/.config/infra-stand-windows/secrets.json`: `os_auth_url`, `os_username`,
   `os_password`, `os_project_id`, `os_region`, `tester_password` (≥ 20 символов), `mcp_auth_key`
   (48 hex). Ключ SSH: `ssh-keygen -t ed25519 -N '' -f ~/.config/infra-stand-windows/id_ed25519`.
2. **Скачать установочный ISO** Windows 11 IoT Enterprise LTSC 2024 x64 (build 26100.1742, 5 144 817 664 байт,
   SHA-256 `4f59662a96fc1da48c1b415d6c369d08af55ddd64e8f1c84e0166d9e50405d7a`):
   - `https://archive.org/download/windows-11-iot-enterprise-ltsc-2024/en-us_windows_11_iot_enterprise_ltsc_2024_x64_dvd_f6b14814.iso`
   - `https://dl.bobpony.com/windows/11/X23-81951_26100.1742.240906-0331.ge_release_svc_refresh_CLIENT_ENTERPRISES_OEM_x64FRE_en-us.iso`
   Зеркала рвут долгие соединения и отдают 429 → качать **чанками по 16 МБ с Range** в 8 потоков,
   чередуя зеркала (`scripts/download_iso.py`), затем сверить SHA-256. Файл 5 ГБ не читать в память
   целиком: в офисе лимит памяти контейнера ~2.8 ГБ.
   Запасной вариант — Evaluation ISO Microsoft (90 дней): `win11x64-enterprise-iot-eval`
   `https://software-static.download.prss.microsoft.com/dbazure/998969d5-f34g-4e03-ac9d-1f9786c66749/26100.1742.240906-0331.ge_release_svc_refresh_CLIENT_IOT_LTSC_EVAL_x64FRE_en-us.iso`
   (SHA-256 `2cee70bd183df42b92a2e0da08cc2bb7a2a9ce3a3841955a012c0f77aeb3cb29`), в `gen_answer.py`
   в этом случае указать `--image-name "Windows 11 IoT Enterprise LTSC 2024 Evaluation"` (индекс 1).
3. **Индекс образа.** `python3 scripts/wim_images.py <iso>` → в `install.wim` три редакции:
   `1: Windows 11 Enterprise LTSC 2024`, `2: Windows 11 IoT Enterprise LTSC 2024`,
   `3: Windows 11 IoT Enterprise Subscription LTSC 2024`. Нужен индекс **2**.
4. **Ответный payload.** Для PE-схемы нужны `autounattend.xml` и `oem/*` (сборка answer-ISO в `scripts/build`
   оставлена только для справки и в CloudCore не используется):
   ```
   python3 scripts/gen_answer.py --out /tmp/answer --image-index 2 \
       --computer-name <product>-vm-win --office-ip <office_ip> --idle-minutes 30
   ```
   В `autounattend.xml`: язык en-US; LabConfig-байпасы TPM/Secure Boot/RAM/CPU/Storage и BypassNRO;
   установка редакции по `/IMAGE/INDEX`; ключ `CGK42-GYN6Y-VD22B-BX98W-J8JXD` (выбирает IoT Enterprise LTSC 2024);
   пользователь `tester` (администратор) с паролем из секретов; автологин; **без `<NetworkLocation>Work</NetworkLocation>`
   в specialize** (в Windows 11 24H2 такого параметра нет → specialize падает с `0x80220001`); `FirstLogonCommands`
   ждут появления `C:\OEM\provision.ps1` и запускают `provision.ps1` (внутри `oem/provision.json`).
5. **Собрать и загрузить PE-образ.**
   - В `win11-iot-ltsc-2024-pe.qcow2`: MBR + активный NTFS-раздел SYSTEM с GRUB2 (`ntldr /bootmgr`), в
     `boot.wim` index 2 («Windows Setup») добавить `curl.exe` из `install.wim`, `run.cmd`, `winpeshl.ini`,
     `startnet.cmd`, payload `OEM` и `autounattend.xml` (из шага 4), а также URL `<wim_url>`.
   - `run.cmd`/`startnet.cmd` при загрузке WinPE: скачать `install.wim` по HTTP, разметить диск (SYSTEM 2 ГБ +
     Windows 68 ГБ), `DISM /Apply-Image /ImageFile:... /Index:2 /ApplyDir:C:\`, скопировать `C:\OEM` и
     `unattend.xml` на системный диск, удалить блоки `<imaging>…Microsoft-Windows-Sysprep-SpBcd…</imaging>` из
     `C:\Windows\System32\Sysprep\ActionFiles\Specialize.xml` (XML-комментарии недопустимы), выполнить
     `bcdboot C:\Windows /s S: /f BIOS`, перезагрузить машину. Правку hive `SYSTEM` через hivex/ntfs-3g делать
     только с удалением `SYSTEM.LOG`, иначе `setup.exe` молча зависнет.
   - Загрузить образ в Glance (образ маленький, ~35 с):
     ```
     python3 scripts/glance_upload.py win11-iot-ltsc-2024-pe.qcow2 win11-iot-ltsc-2024-pe qcow2 \
         os_type=windows hw_firmware_type=bios hw_vif_model=e1000e architecture=x86_64 --replace
     ```
     Свойства `os_type=windows`, `hw_vif_model=e1000e`, `hw_firmware_type=bios` обязательны: по ним Nova
     выбирает NIC e1000e (нужен WinPE) и прошивку BIOS. Не загружать в Glance ISO/образы больше ~1,5–2 ГБ
     прямым PUT — будет 504; `web-download` не использовать.
6. **Временный HTTP-сервер с `install.wim`.** Поднять HTTP-доступ к `install.wim` (4 334 322 774 байт) для
   WinPE (например, временный Linux-инстанс/сервер в CloudCore с публичным адресом или другой доступный
   HTTP-сервер); проверить скачивание. Это только на время установки: после установки сервер погасить/удалить,
   в Glance `install.wim` не загружается.
7. **Доступ.** `python3 scripts/ensure_access.py --sg windows-vm --office-ip <office_ip> --keypair windows-vm`
   — Security Group `windows-vm` (ingress 22, 3389, 8000 tcp и icmp только с `<office_ip>/32`, egress любой)
   и ключ `windows-vm` в Nova из `id_ed25519.pub`.
8. **Сервер.**
   ```
   python3 scripts/create_server.py --name <product>-vm-windows --network Internet-18 \
       --flavor skyhost.vds-8 --pe-image win11-iot-ltsc-2024-pe \
       --sg windows-vm --keypair windows-vm --config-out ~/.config/infra-stand-windows/config.json
   ```
   Создаёт порт с SG (IP известен сразу), затем сервер с `imageRef` = PE-образ; никаких Cinder-томов и
   CD-ROM в BDM нет. После готовности пишет `~/.config/infra-stand-windows/config.json` (0600) с полями
   `server_id`, `name`, `ip`, `mcp_url`, `os_region`, `idle_minutes`, `start_timeout_seconds`,
   `tool_timeout_ms`, `connect_timeout_ms`, `long_command_threshold`, `ssh`. `tool_timeout_ms` — 180000 (3 минуты),
   `connect_timeout_ms` — 8000, `long_command_threshold` — 800; новые ключи имеют дефолты, старый конфиг совместим.
9. **Установка** идёт сама 15–25 минут: WinPE скачивает `install.wim` по HTTP, размечает диск, применяет
   образ, копирует `C:\OEM` и `unattend.xml`, делает `bcdboot` и перезагружается; затем specialize/OOBE,
   создаёт `tester`, автологинится и запускает `C:\OEM\provision.ps1`.
   Признаки готовности: порт 22/8000 отвечает; через консоль noVNC в Horizon виден рабочий стол;
   в Windows есть `C:\OEM\PROVISION_DONE.txt` и `C:\OEM\logs\provision.log`.
   📄 Кадр noVNC в графическом режиме гостя может не обновляться (отчёты 22.12.2026, см. «Грабли») —
   готовность подтверждать портами 22/8000, `PROVISION_DONE.txt` и `windows_vm_status`, а не картинкой консоли.
10. **Провижининг** (один раз при первом входе, `scripts/oem/provision.ps1`, лог `C:\OEM\logs\provision.log`):
    скрипт ждёт `provision.json`; RDP включён (fDenyTSConnections=0, NLA=1); OpenSSH Server из Win32-OpenSSH MSI
    (служба авто, `PasswordAuthentication no`, ключ `id_ed25519.pub` в
    `C:\ProgramData\ssh\administrators_authorized_keys`); `uv` + `uv tool install windows-mcp` (Windows-MCP 0.9.1,
    Python 3.15.3); `~/.windows-mcp/config.toml` (streamable-http, `0.0.0.0:8000`, `auth_key`,
    `ip_allowlist [<office_ip>/32]`, control relaxed, `consent_countdown_seconds = 0`); обёртка `start-server.cmd`
    (`WINDOWS_MCP_STATELESS_HTTP=1`, `ANONYMIZED_TELEMETRY=false`, `WINDOWS_MCP_SCREENSHOT_BACKEND=mss`,
    `WINDOWS_MCP_DISABLE_FLASH=1`; фактический backend скриншотов в логе — `pillow`) и задача `windows-mcp-server`
    при входе; автологин в реестре (`AutoAdminLogon`, `DefaultPassword`, `ForceAutoLogon=1`); `powercfg` без
    сна/гибернации; `NoAutoUpdate=1`; снята блокировка экрана (`ScreenSaveActive=0`, `DisableLockWorkstation=1`,
    `InactivityTimeoutSecs=0`); служба watchdog `C:\ProgramData\infra-stand-windows\idle-shutdown.ps1` +
    `idle-shutdown.json` и задача `IdleShutdown` раз в минуту (`schtasks /SC MINUTE /MO 1 /RU tester /IT /RL HIGHEST`);
    правило фаервола на 8000 только с `<office_ip>`.
11. **Мост в офисе.**
    ```
    mkdir -p ~/.local/share/infra-stand-windows/bridge && cd ~/.local/share/infra-stand-windows/bridge
    cp .../scripts/bridge/{server.mjs,package.json} . && npm i --no-audit --no-fund
    # config.json уже записан шагом 8
    ```
    Блок ниже — готовый артефакт для `meta`: глобальный конфиг OpenCode
    `~/.config/opencode/opencode.jsonc` правит `meta` по задаче PM (файл может быть 444, CLI `opencode`
    в контейнере офиса нет — правка файлом). Developer сам конфиг не правит, после применения проверяет MCP.
    Блок:
    ```jsonc
    "mcp": {
      "servers": {
        "windows": {
          "type": "local",
          "command": ["/usr/local/bin/node", "/home/openchamber/.local/share/infra-stand-windows/bridge/server.mjs"],
          "cwd": "/home/openchamber/.local/share/infra-stand-windows/bridge",
          "pool": true,
          "timeout": { "execution": 240000 }
        }
      }
    }
    ```
    OpenCode перечитывает конфиг сам (или `/reload`). Мост читает `~/.config/infra-stand-windows/{config,secrets}.json`;
    `config.example.json` в скилле содержит `tool_timeout_ms: 180000`, `connect_timeout_ms: 8000`,
    `long_command_threshold: 800`. Внутренний таймаут вызова моста — 3 минуты (большее `tool_timeout_ms`, например
    старое значение 3600000, обрезается до 180000); `timeout.execution` у OpenCode — внешний предел с запасом.
    `pool: true` — один процесс моста на все проекты офиса. Порт 8000 не держится открытым между вызовами:
    мост открывает одну короткую MCP-сессию на вызов (`Connection: close`) и закрывает её.
12. **Уборка и секреты.** Остановить/удалить временный HTTP-сервер с `install.wim`; удалить локальные
    `/tmp/answer/` и временные файлы, если они больше не нужны. PE-образ `win11-iot-ltsc-2024-pe` содержит
    `autounattend.xml` и OEM-payload (включая `provision.json` с паролем): держать его `private`, не публиковать;
    при утечке перевыпустить `tester_password`/`mcp_auth_key` и пересобрать образ.
13. **Проверка.**
    - `windows_vm_status` → `status: ACTIVE`, `mcp_ready: true`.
    - `windows_Screenshot` → рабочий стол 1024×768.
    - `windows_PowerShell`: `[Environment]::OSVersion.VersionString` → `10.0.26100`;
      `hostname` → `<product>-vm-win`.
    - `windows_App({"mode": "launch", "name": "notepad"})` и снять экран — окно на скриншоте.
    - SSH: `ssh -i ~/.config/infra-stand-windows/id_ed25519 tester@<ip> hostname`.
    - Авто-выключение: на машине в `C:\ProgramData\infra-stand-windows\idle-shutdown.json` поставить
      `idle_minutes: 2`, ничего не делать ~2,5–3 минуты → `windows_vm_status` → `SHUTOFF` (на практике ~145 с);
      вернуть `idle_minutes: 30`, разбудить `windows_vm_start` (~90 с) и убедиться, что `mcp_ready: true`
      (обычный вызов Windows-MCP тоже будит машину за ~85 с).

## Пересоздание стенда

Удалить сервер (`DELETE /servers/{id}`) и повторить шаги 4–13: PE-образ `win11-iot-ltsc-2024-pe` остаётся
в Glance (или пересобрать его), но нужен временный HTTP-сервер с `install.wim` — активного установочного ISO
и базового образа Windows в Glance нет. Снимок через Nova `createImage` не завершился (>12 минут `saving`,
удалён); чистая пересборка сейчас возможна только повторным запуском PE-схемы.

## Что не работает в этом CloudCore (не повторять)

- **Cinder-тома:** создание тома (`rbd1` и `__DEFAULT__`) сразу `error`; прежняя схема скрипта с root-томом
  и CD-ROM из томов нерабочая.
- **Nova local/BDM:** `destination_type=local` + `source_type=image` для диска отклоняется; CD-ROM
  `destination_type=local` не загружается; `imageRef` с ISO даёт CD-ROM без диска; blank-диск ограничен
  `ephemeral_gb=0`.
- **Glance:** прямой PUT ISO/образа >1,5–2 ГБ — 504 через ~120 с; `web-download` import зависает после удаления
  образа в `importing`.

## Грабли (из практики)

- WinPE без драйвера e1000 (82540EM): обязательно `hw_vif_model=e1000e` (82574L); у Windows 11 драйвер встроен.
- `<NetworkLocation>Work</NetworkLocation>` в specialize Windows 11 24H2 → specialize падает с `0x80220001`;
  параметр убран из `gen_answer.py`.
- `FirstLogonCommands` выполняются асинхронно: команда ждёт появления `C:\OEM\provision.ps1`, а скрипт —
  `provision.json`; без ожидания провижининг стартует раньше файлов и падает.
- Offline `DISM apply` + `bcdboot`: модуль `Sysprep_Online_Specialize_Bcd` падает с `0xC0000098` — нужно удалить
  блоки `<imaging>…Microsoft-Windows-Sysprep-SpBcd…</imaging>` из `C:\Windows\System32\Sysprep\ActionFiles\Specialize.xml`
  (XML-комментарии в нём недопустимы). Правка hive `SYSTEM` через hivex/ntfs-3g без удаления `SYSTEM.LOG` молча
  вешает `setup.exe`.
- Windows-MCP 0.9.1 на Python 3.15.3: у инструмента `App` схема `mode`/`name` (`mode: launch`, `name: notepad`),
  не `action`/`app`. В `start-server.cmd` — `WINDOWS_MCP_SCREENSHOT_BACKEND=mss` и `WINDOWS_MCP_DISABLE_FLASH=1`;
  фактический backend скриншотов в логе — `pillow`, скриншоты работают.
- Блокировка экрана: `ScreenSaveActive=0`, `DisableLockWorkstation=1`, `InactivityTimeoutSecs=0`.
- Долгие HTTP-соединения с зеркалами ISO рвутся, archive.org отдаёт 429 — качать только чанками с Range
  и повторами (`scripts/download_iso.py`), итог сверять по SHA-256.
- 5-гигабайтный файл нельзя читать в память (лимит памяти контейнера офиса ~2.8 ГБ): анализ WIM, SHA-256 и загрузка
  потоково; большие ответы и файлы в контейнере офиса не читать целиком.
- Без virtio-драйверов (диск ide, NIC e1000e) установка и сеть работают сразу; virtio-win ISO не нужен.
- В облаке нет snapshots (квота 0) и `createImage` не завершился — чистое состояние стенда делается пересозданием
  по PE-схеме, не снапшотом.
- Если `consent_countdown_seconds` не обнулить, перед каждым новым периодом управления появится
  диалог согласия на 10 секунд.
- Watchdog должен работать в интерактивном сеансе `tester` (не SYSTEM): `GetLastInputInfo` из сессии 0
  не видит ввод пользователя и машина выключится при активной работе.
- Ограничения ОС: в IoT Enterprise LTSC 2024 нет Store, winget, VC++ Redistributable, DirectX и медиа-кодеков;
  без вложенной виртуализации нет WSL2, Hyper-V и Windows-контейнеров.
- 📄 Консоль noVNC в графическом режиме гостя: кадр не обновляется; ввод в этом режиме не подтверждён;
  в пикере OpenCore и в recovery клавиатура работает (отчёты разработчика, сессия
  `ses_d653620b4ffeRHBGrAdO29LBqX`, 22.12.2026). По застывшему кадру состояние гостя не оценивать.
- 📄 Файлы, скачанные на стенде через прокси (MSI OpenSSH, установщик `uv`, ключ, скрипты), проверять по содержимому:
  вместо файла может прийти ответ прокси (в прогоне 22.12.2026 в `administrators_authorized_keys` записался
  318-байтовый HTTP-ответ вместо ключа; отчёты разработчика, сессия `ses_d653620b4ffeRHBGrAdO29LBqX`).
