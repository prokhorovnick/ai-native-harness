# Эксплуатация стенда <product>-vm-windows

Инструменты моста, проверки, правила и статус проверок платформенного стенда. Общий жизненный цикл и раннер — `infra-stand`.

## Когда использовать

- Нужна машина с Windows для тестирования приложений: запустить программу, прогнать тест, посмотреть экран, выполнить PowerShell-команду или скрипт, перенести файл.
- Нужно развернуть новый стенд `<product>-vm-windows` или пересоздать существующий из образа.

## Когда не использовать

- Любые другие серверы CloudCore на Linux — это `infra-cloudcore`.
- Проектирование инфраструктуры продукта и состав серверов — это `design-enterprise`.
- Код продукта и автотесты к изменённому коду — это `developer`.

## Действия

1. Машина управляется MCP-сервером `windows` (зарегистрирован в глобальном конфиге OpenCode офиса). Мост даёт 25 инструментов:
   - `windows_vm_status` — состояние: ACTIVE/SHUTOFF, IP, отвечает ли Windows-MCP. Машину не включает;
   - `windows_vm_start`, `windows_vm_stop` — включить / выключить (обычно не нужны: рабочий инструмент включает машину сам);
   - `windows_vm_keepalive` — отметить активность на машине (для длинных операций вне MCP);
   - инструменты Windows-MCP 0.9.1 (Python 3.15.3): `Screenshot`, `Snapshot`, `Click`, `Type`, `Scroll`, `Move`, `Shortcut`, `Wait`, `WaitFor`, `App`, `PowerShell`, `FileSystem`, `Process`, `Clipboard`, `Registry`, `Notification`, `Scrape`, `MultiSelect`, `MultiEdit`, `ControlStatus`, `DisplayInventory`. Называются `windows_<Имя>`, в Code Mode — `tools.windows.<Имя>(...)`.
   Любой инструмент Windows-MCP сам включает выключенную машину и ждёт готовности (~85–90 с; до ~2 мин).
   Мост работает так: таймаут вызова — 3 минуты (`tool_timeout_ms` = 180000, жёсткий предел; большее значение обрезается), таймаут подключения — 8 секунд (`connect_timeout_ms` = 8000); одна короткая MCP-сессия на вызов с `Connection: close`, между вызовами открытого соединения к порту 8000 нет (поэтому watchdog не считает простой активным); список инструментов берётся из кэша `~/.config/manage-windows/tools-cache.json` (при отсутствии — минимальный fallback-список); длинные команды PowerShell длиннее 800 символов (`long_command_threshold`) выполняются через временный `.ps1` на машине (пишется чанками через `FileSystem`) и всегда удаляются; в лог моста пишутся начало/конец вызова, имя инструмента, длина команды, состояние машины до/после и длительность; если машина выключилась посреди работы, вызов прерывается с понятной ошибкой `windows tool "<имя>" failed: VM ... shut down during the call`.
2. Посмотреть экран — `windows_Screenshot` (возвращает картинку и список окон; backend в логе — `pillow`, несмотря на `WINDOWS_MCP_SCREENSHOT_BACKEND=mss`). Запустить приложение — `windows_App` со схемой `mode`/`name`, например `windows_App({"mode": "launch", "name": "notepad"})` (не `action`/`app`); выполнить команду — `windows_PowerShell`; работать с файлами — `windows_FileSystem`.
3. Файлы и логи: по SSH `ssh -i ~/.config/manage-windows/id_ed25519 tester@<ip>` (пользователь `tester` — администратор, вход только по ключу), копирование — `scp -i ~/.config/manage-windows/id_ed25519 <файл> tester@<ip>:C:/test/`. В ssh по умолчанию PowerShell.
4. Проверка стенда: `windows_vm_status` → `status: ACTIVE`, `mcp_ready: true`; `windows_Screenshot` → рабочий стол 1024×768; `windows_PowerShell` с `[Environment]::OSVersion.VersionString` (Windows 11 IoT Enterprise LTSC 2024 — `10.0.26100`); `windows_App` `notepad` и снять экран. После холодной перезагрузки проверено 2026-12-24: автологин `tester` в консоль, задача `windows-mcp-server` Running (At logon), порт 8000 Listen, MCP `initialize`/`tools/list` (21 инструмент) и `PowerShell` (`10.0.26100.0`, Status Code 0) отвечают; при восстановлении после RDP не забыть `DefaultPassword` (см. `references/rdp.md`), доказательство — `state/windows-mcp-after-rdp.json`.
5. Развёртывание или пересоздание — по `references/deploy.md`: рабочий путь CloudCore — загрузочный qcow2-образ `win11-iot-ltsc-2024-pe` (WinPE) в Glance как `imageRef` сервера; WinPE скачивает `install.wim` с временного HTTP-сервера, размечает диск (SYSTEM 2 ГБ + Windows 68 ГБ), применяет `DISM /Apply-Image /Index:2`, копирует `C:\OEM` и `unattend.xml`, делает `bcdboot`, перезагружается; дальше specialize/OOBE, автологин `tester` и `provision.ps1`. Вариант с томами Cinder и CD-ROM в этом CloudCore не работает.
6. Сдавать результат: состояние (`status`), IP, что проверено (скриншот, версия ОС, запуск приложения).

## Правила

- **Машина выключается сама после 30 минут простоя.** Выключенная машина (SHUTOFF) — нормальное состояние стенда, она не тарифицируется. Не отключать задачу `IdleShutdown`, не поднимать порог и не выключать машину вручную без нужды. Длинную операцию, которая идёт на машине без вызовов MCP (например, SSH-скрипт), держать включённой через `windows_vm_keepalive`.
- Активность для watchdog: ввод с клавиатуры/мыши (включая синтетический ввод Windows-MCP), RDP-клиент на 3389, соединение к Windows-MCP на 8000 (мост держит его только на время вызова; между вызовами соединения нет), загрузка CPU ≥ 15%, файл `C:\ProgramData\manage-windows\keepalive`. Нет активности дольше `idle_minutes` (30) — `shutdown /s /t 60`; активность вернулась за эти 60 секунд — `shutdown /a`.
- ОС — Windows 11 IoT Enterprise LTSC 2024 (build 26100, редакция Index 2 в образе): официальная лёгкая Windows 11 без Store, Edge и потребительских приложений; TPM, Secure Boot и UEFI необязательны — ставится на legacy BIOS/MBR. Не заменять на Tiny11/Pro без причины.
- NIC стенда — `e1000e` (82574L, `hw_vif_model=e1000e`): у WinPE нет драйвера e1000 (82540EM), а у Windows 11 драйвер e1000e встроен. Firmware — legacy BIOS/MBR, диск — IDE.
- Доступ к машине — только через Security Group `windows-vm`: порты 22, 3389, 8000 и ICMP с IP сервера офиса (`<IP офиса>/32`). Наружу порты не открывать; свой IP добавлять точечным правилом (`infra-cloudcore`), не `0.0.0.0/0`.
- RDP: `tester@<ip>:3389`; реальный RDP-вход проверен 2026-12-24 (FreeRDP с `aidi-ss-01`, `rdp-tcp#0 tester Active`, событие 4624 LogonType=10; см. `references/rdp.md`, `state/windows-rdp.json`). Пароль — в служебном хранилище `~/.config/manage-windows/secrets.json` (поле `tester_password`, файл 0600), в чат, задачи и репозиторий не печатать. Файл заполняется значением из `office-secrets` (механизмом `office-secrets`, значение не печатать) или берётся уже настроенным; напрямую из `~/.config/openchamber/**` и `opencode.db` секреты не читать. Экран без RDP — консоль noVNC: токен `POST /servers/{id}/action {"os-getVNCConsole": {"type": "novnc"}}`, драйвер `infra-stand-macos/scripts/console/console.mjs` (RFB-over-WebSocket: `capture`, `key`, `type`, `click`, `wait`; перед первым запуском `npm ci`), проверенный адрес и ограничения — `infra-stand-macos/references/console.md`; либо `windows_Screenshot`. Блокировка экрана снята (`ScreenSaveActive=0`, `DisableLockWorkstation=1`, `InactivityTimeoutSecs=0`).
- 📄 Консоль noVNC в графическом режиме гостя: кадр не обновляется; ввод в этом режиме не подтверждён; в пикере OpenCore и в recovery клавиатура работает (отчёты разработчика, сессия `ses_d653620b4ffeRHBGrAdO29LBqX`, 22.12.2026; пикер и recovery — macOS-стенд). Состояние гостя в графическом режиме по консоли не оценивать: экран — `windows_Screenshot`.
- 📄 Файлы, скачанные на стенде через прокси, проверять по содержимому: вместо ключа, скрипта или MSI может прийти ответ прокси (в прогоне 22.12.2026 в `administrators_authorized_keys` записался 318-байтовый HTTP-ответ вместо ключа — SSH по ключу не работал; отчёты разработчика, сессия `ses_d653620b4ffeRHBGrAdO29LBqX`).
- Секреты (`tester_password`, `mcp_auth_key`, `os_password`, `os_username`, `os_project_id`) — только в `~/.config/manage-windows/secrets.json`; конфиг моста — `~/.config/manage-windows/config.json` (0600): `server_id`, `name`, `ip`, `mcp_url`, `os_region`, `idle_minutes`, `start_timeout_seconds`, `tool_timeout_ms`, `connect_timeout_ms`, `long_command_threshold`, `ssh` (новые ключи имеют дефолты 180000, 8000 и 800; старый конфиг с `tool_timeout_ms: 3600000` совместим — мост обрежет его до 3 минут). Нет секрета, а заказчик запретил вопросы и карточки — блокер в отчёте, не обходить запрет. PE-образ `win11-iot-ltsc-2024-pe` содержит `autounattend.xml` и OEM-payload (включая `provision.json` с паролем): хранить только `private`, не публиковать; после утечки перевыпустить пароль и пересобрать образ.
- Стенд тестовый, не продакшен: ценные данные не хранить. Чистое состояние — пересоздание сервера по PE-схеме из `references/deploy.md` (снимок через Nova `createImage` не завершился, готового ISO/базового образа Windows в Glance нет; сборка PE идёт с временным HTTP-сервером для `install.wim`).
- Имена: стенд продукта — `<product>-vm-windows`, компьютер в Windows — до 15 символов (`<product>-vm-win`).
- Сервер офиса `<сервер офиса>` (<IP офиса>) неприкосновенен.

### Среда сборки и раннер

Раннер, «сердцебиение» и общие правила — `infra-stand/references/runner.md`; тулчейн и `runner.envs` — `references/build-env.md`; конвейер — `developer-ci`.

## Ограничения

- Не печатать значения секретов из `secrets.json`.
- Не править глобальный конфиг OpenCode (`~/.config/opencode/opencode.jsonc`) самому — блок MCP передаётся PM для `meta`.
- Не трогать сервер офиса и чужие серверы.
- Не открывать RDP, SSH и MCP-порт в интернет.
- Не менять на машине авто-выключение (`IdleShutdown`, `idle-shutdown.json`) и автологин без причины.
- Не хранить в репозитории пароли, ключи и `provision.json`.
- Не делать ставку на Store, winget, VC++ Redistributable, DirectX, медиа-кодеки, WSL2, Hyper-V или Windows-контейнеры — на этом стенде их нет.
- Не пересоздавать стенд через Cinder-тома/CD-ROM или `web-download` Glance: в этом CloudCore это не работает (см. `references/deploy.md`).
