# Развернуть или пересоздать Windows-стенд

Цель: стенд `<product>-vm-windows` с Windows 11 IoT Enterprise LTSC 2024, RDP, OpenSSH по ключу, Windows-MCP на 8000 и авто-выключением через 30 минут простоя.

Предусловия: решение designer; проект CloudCore с квотой не меньше 4 vCPU и 8 ГБ RAM; сеть с публичным IPv4; IP сервера офиса; профиль доступа CloudCore и ключ пароля; образ `win11-iot-ltsc-2024-pe` в Glance (есть) либо собирается на шагах 2–5.

Входные данные: имя стенда (с префиксом продукта), флейвор, сеть, IP офиса, `<wim_url>`, `tester_password` (не меньше 20 символов), `mcp_auth_key` (48 hex).

Подробности, ограничения облака и грабли — `references/deploy.md`. Полное пересоздание по PE-схеме не выполнялось после первой установки (📄).

### Шаг 1. Подготовить секреты и ключ

- Предусловие: профиль доступа и ключ пароля доступны.
- Команда: записать `~/.config/manage-windows/secrets.json` (права 0600) с полями `os_auth_url`, `os_username`, `os_password`, `os_project_id`, `os_region`, `tester_password`, `mcp_auth_key`; `ssh-keygen -t ed25519 -N '' -f ~/.config/manage-windows/id_ed25519`.
- Ожидается: файл секретов и пара ключей на месте.
- Проверка: `test -s ~/.config/manage-windows/secrets.json && test -s ~/.config/manage-windows/id_ed25519`.
- Если не так: секрета нет — приватная карточка; вопросы запрещены — блокер в отчёте.
- Повторный запуск: повторная запись перезаписывает файл; ключ не пересоздавать, если он уже есть.

### Шаг 2. Скачать установочный ISO

- Предусловие: шаг 1 прошёл; образ PE ещё не собран или нужен `install.wim`.
- Команда: `python3 scripts/download_iso.py "https://archive.org/download/windows-11-iot-enterprise-ltsc-2024/en-us_windows_11_iot_enterprise_ltsc_2024_x64_dvd_f6b14814.iso,https://dl.bobpony.com/windows/11/X23-81951_26100.1742.240906-0331.ge_release_svc_refresh_CLIENT_ENTERPRISES_OEM_x64FRE_en-us.iso" <iso> 5144817664 4f59662a96fc1da48c1b415d6c369d08af55ddd64e8f1c84e0166d9e50405d7a` — чанки по 16 МБ с Range в 8 потоков, чередуя зеркала; скрипт сам сверяет SHA-256.
- Ожидается: ISO Windows 11 IoT Enterprise LTSC 2024 x64 (5 144 817 664 байт), SHA-256 совпал.
- Проверка: `sha256sum <iso>` совпадает с эталоном.
- Если не так: зеркала отдают 429 или рвут соединение — повторить с паузой; файл 5 ГБ не читать в память целиком.
- Повторный запуск: докачка с проверкой по SHA-256.

### Шаг 3. Определить индекс образа

- Предусловие: ISO скачан.
- Команда: `python3 scripts/wim_images.py <iso>`
- Ожидается: в `install.wim` три редакции; нужна `2: Windows 11 IoT Enterprise LTSC 2024`.
- Проверка: вывод содержит индекс 2.
- Если не так: индекс другой — указать его в шаге 4.
- Повторный запуск: безопасен.

### Шаг 4. Собрать ответный payload

- Предусловие: шаг 3 прошёл.
- Команда: `python3 scripts/gen_answer.py --out /tmp/answer --image-index 2 --computer-name <product>-vm-win --office-ip <office_ip> --idle-minutes 30`
- Ожидается: `autounattend.xml` и `oem/*` в `/tmp/answer`.
- Проверка: файлы существуют; в `autounattend.xml` нет `<NetworkLocation>Work</NetworkLocation>`.
- Если не так: ошибка генерации — вывод скрипта.
- Повторный запуск: перезапись файлов безопасна.

### Шаг 5. Собрать и загрузить PE-образ

- Предусловие: шаг 4 прошёл; сборка образа выполняется на сборщике.
- Команда: собрать `win11-iot-ltsc-2024-pe.qcow2` (MBR + NTFS SYSTEM с GRUB2, `boot.wim` index 2 с `curl.exe`, `run.cmd`, `winpeshl.ini`, `startnet.cmd`, payload `OEM`, `autounattend.xml`, `<wim_url>`); загрузить: `python3 scripts/glance_upload.py win11-iot-ltsc-2024-pe.qcow2 win11-iot-ltsc-2024-pe qcow2 os_type=windows hw_firmware_type=bios hw_vif_model=e1000e architecture=x86_64 --replace`.
- Ожидается: образ в Glance со статусом `active`.
- Проверка: `python3 skills/infra/infra-cloudcore/scripts/cc.py images` содержит образ.
- Если не так: образ больше 1,5–2 ГБ прямым PUT даёт 504 — уменьшить образ; `web-download` не использовать.
- Повторный запуск: `--replace` перезаписывает образ.

### Шаг 6. Поднять временный HTTP-сервер с `install.wim`

- Предусловие: шаг 5 прошёл.
- Команда: поднять HTTP-доступ к `install.wim` (4 334 322 774 байт) на время установки.
- Ожидается: файл доступен по `<wim_url>`.
- Проверка: `curl -sI <wim_url>` возвращает 200 и размер файла.
- Если не так: адрес недоступен с инстанса — проверить сеть и группу безопасности.
- Повторный запуск: безопасен.

### Шаг 7. Подготовить доступ

- Предусловие: шаг 1 прошёл.
- Команда: `python3 scripts/ensure_access.py --sg windows-vm --office-ip <office_ip> --keypair windows-vm`
- Ожидается: группа безопасности `windows-vm` (22, 3389, 8000 tcp и icmp только с `<office_ip>/32`) и ключевая пара.
- Проверка: `python3 skills/infra/infra-cloudcore/scripts/cc.py secgroups` содержит `windows-vm`.
- Если не так: ошибка API — `infra-cloudcore/references/diagnose.md`.
- Повторный запуск: идемпотентен.

### Шаг 8. Создать сервер

- Предусловие: шаги 5–7 прошли.
- Команда: `python3 scripts/create_server.py --name <product>-vm-windows --network <network> --flavor <flavor> --pe-image win11-iot-ltsc-2024-pe --sg windows-vm --keypair windows-vm --config-out ~/.config/manage-windows/config.json`
- Ожидается: сервер создан, `~/.config/manage-windows/config.json` (0600) записан.
- Проверка: `python3 skills/infra/infra-cloudcore/scripts/cc.py servers --prefix <префикс>` содержит `<product>-vm-windows` со статусом `ACTIVE`.
- Если не так: `server exists` — дубль не создаётся; ошибка API — диагностика.
- Повторный запуск: при существующем сервере скрипт не создаёт дубль.

### Шаг 9. Дождаться установки

- Предусловие: шаг 8 прошёл; установка идёт 15–25 минут.
- Команда: наблюдать порты 22 и 8000; при необходимости консоль noVNC.
- Ожидается: порты отвечают; в Windows есть `C:\OEM\PROVISION_DONE.txt` и `C:\OEM\logs\provision.log`.
- Проверка: `windows_vm_status` → `status: ACTIVE`, `mcp_ready: true`.
- Если не так: кадр noVNC в графическом режиме может не обновляться (📄) — готовность подтверждать портами и файлами, не картинкой.
- Повторный запуск: безопасен.

### Шаг 10. Проверить провижининг

- Предусловие: шаг 9 прошёл.
- Команда: `windows_PowerShell` с `Get-Content C:\OEM\logs\provision.log -Tail 20`.
- Ожидается: провижининг завершён без ошибок: RDP, OpenSSH по ключу, Windows-MCP, автологин, watchdog.
- Проверка: `C:\OEM\PROVISION_DONE.txt` существует.
- Если не так: ошибка в логе — исправить и повторить `provision.ps1` вручную.
- Повторный запуск: безопасен.

### Шаг 11. Установить мост

- Предусловие: шаг 10 прошёл.
- Команда: `mkdir -p ~/.local/share/manage-windows/bridge && cp scripts/bridge/server.mjs scripts/bridge/package.json ~/.local/share/manage-windows/bridge/ && cd ~/.local/share/manage-windows/bridge && npm i --no-audit --no-fund`; блок конфигурации MCP-сервера `windows` передать PM для meta.
- Ожидается: зависимости установлены; meta зарегистрировал мост.
- Проверка: `windows_vm_status` отвечает.
- Если не так: мост не запускается — вывод `node server.mjs`; регистрацию в глобальной конфигурации выполняет только meta. Путь моста в блоке конфигурации должен совпадать с фактическим каталогом установки: в `references/deploy.md` блок для meta указывает исторический каталог `infra-stand-windows`.
- Повторный запуск: `npm i` переустанавливает зависимости.

### Шаг 12. Убрать временные ресурсы

- Предусловие: шаг 11 прошёл.
- Команда: остановить и удалить временный HTTP-сервер с `install.wim`; удалить `/tmp/answer/`.
- Ожидается: временных ресурсов нет.
- Проверка: `<wim_url>` больше не отвечает; каталог удалён.
- Если не так: сервер остался — удалить по решению designer.
- Повторный запуск: безопасен.

### Шаг 13. Проверить стенд и сдать

- Предусловие: шаг 12 прошёл.
- Команда: `windows_vm_status`; `windows_Screenshot`; `windows_PowerShell` с `[Environment]::OSVersion.VersionString` и `hostname`; `windows_App({"mode": "launch", "name": "notepad"})`; `ssh -i ~/.config/manage-windows/id_ed25519 tester@<ip> hostname`; проверка авто-выключения с `idle_minutes: 2` и возвратом 30.
- Ожидается: `10.0.26100`; имя компьютера; окно notepad на снимке; SSH отвечает; стенд выключается по простою и просыпается.
- Проверка: все признаки получены; авто-выключение проверено.
- Если не так: авто-выключение не проверено — стенд не сдаётся.
- Повторный запуск: безопасен.

Критерий готовности: стенд ACTIVE, RDP и SSH работают, Windows-MCP отвечает, авто-выключение проверено, знание обновлено, шаг плана отмечен.
