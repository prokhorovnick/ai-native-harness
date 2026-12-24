# RDP-вход на стенд `<product>-vm-windows`

Проверено на `<product>-vm-windows` 2026-12-24 ✅. MCP/SSH — основной канал управления агентом; RDP — встроенный сервер Windows и отдельный путь доступа/приёмки. RDP-клиент нужен только для проверки входа/резерва, не для агентской работы.

## 1. Проверка сервера на Windows

- `fDenyTSConnections=0`, `UserAuthentication=1` (NLA), `SecurityLayer=2`, `PortNumber=3389` в `HKLM\SYSTEM\CurrentControlSet\Control\Terminal Server(\\WinStations\\RDP-Tcp)`.
- Службы `TermService`, `UmRdpService`, `SessionEnv` — Running; `netstat` слушает `0.0.0.0:3389` и `[::]:3389`; правила фаервола `RemoteDesktop-UserMode-In-TCP/UDP` включены.
- Доступ снаружи — только через группу безопасности `<product>-vm-windows` (tcp 3389 с конкретного IP клиента; временное точечное правило можно добавить и удалить после проверки, не `0.0.0.0/0`).
- Пароль `tester` — в `~/.config/manage-windows/secrets.json` (поле `tester_password`, 0600), не печатать. Проверка учётки без печати пароля: `PrincipalContext('Machine').ValidateCredentials('tester', pw)` → `True`.

## 2. Клиент и проверка

- Клиент — внешний FreeRDP (`xfreerdp3`) на тестовом Linux-стенде/в контейнере; на рабочем офисе пакеты не ставить. Для полного сеанса нужен X-сервер: `Xvfb :99 -screen 0 1280x800x24` и `DISPLAY=:99`.
- Проверка NLA/пароля: `xfreerdp3 /v:<ip>:3389 /u:tester /d:. /p:<pw> /cert:ignore +auth-only /sec:nla`. Ошибки `com.winpr.sspi.Kerberos ... Cannot find KDC` — штатный fallback на NTLM; признак успеха — `NTLMSSP ... Authentication complete` и код 0 (строка `Authentication only, exit status 1` означает true, не ошибку).
- Полный сеанс: `DISPLAY=:99 xfreerdp3 /v:<ip>:3389 /u:tester /d:. /p:<pw> /cert:ignore /size:1280x800` (пароль не логировать; лучше `/from-stdin` или временный файл 0600).
- Проверка: `qwinsta` на Windows показывает `rdp-tcp#0 tester <ID> Active`; Security Event `4624` с `LogonType=10` и `IpAddress` клиента; в сессии RDP работают `explorer` и `rdpclip` (`SessionId` RDP-сессии); скриншот RDP-рабочего стола снимать `DISPLAY=:99 scrot <файл>.png`.

## 3. Критичная грабля: `fSingleSessionPerUser=1` и автологин

На стенде включён `fSingleSessionPerUser=1` и автологин `tester` в консоль. При RDP-входе тем же `tester` Windows создаёт RDP-сессию, но через ~5–6 с отключает её (`ERRINFO_RPC_INITIATED_DISCONNECT`: «disconnection was initiated by an administrative tool on the server in another session»), а консольная сессия остаётся/восстанавливается. `logoff` консоли без отключения автологина не помогает — автологин сразу создаёт новую консольную сессию.

Порядок проверки:
1. Временно: `HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon` → `AutoAdminLogon=0`, `ForceAutoLogon=0`.
2. `logoff <ID консольной сессии tester>`; `qwinsta` — активной консольной сессии `tester` нет.
3. Запустить внешний RDP-сеанс; проверить `qwinsta` (`rdp-tcp#0 tester ... Active`), событие 4624 LogonType=10, `explorer`/`rdpclip` в RDP-сессии, снять скриншот.
4. Завершить RDP-клиент; восстановить **все** параметры автологина: `AutoAdminLogon=1`, `ForceAutoLogon=1`, `DefaultUserName=tester`, `DefaultDomainName=<PRODUCT>-VM-WIN` **и `DefaultPassword`** (иначе после перезагрузки консоль остаётся на экране входа, `windows-mcp-server` не стартует и порт 8000 не слушается); перезагрузить Windows (`shutdown /r /t 2 /f`), проверить `qwinsta` — консоль `tester` снова Active, `windows-mcp-server` Running, порт 8000 Listen, MCP `initialize`/`tools/list`/PowerShell отвечает; после проверки выключить стенд (`SHUTOFF`, не удалять). Доказательство — `state/windows-mcp-after-rdp.json`.
5. Удалить временные правила SG и временные пакеты/скрипты на тестовом клиенте.

Доказательство проверки: [`state/windows-rdp.json`](../../../../../docs/processes/state/windows-rdp.json), скриншот [`state/windows-rdp-desktop.png`](../../../../../docs/processes/state/windows-rdp-desktop.png).
