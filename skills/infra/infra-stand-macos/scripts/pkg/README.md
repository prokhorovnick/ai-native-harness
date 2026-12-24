# Исходники пакета `admin-skipsetup.pkg` 1.2 (без секретов)

Пакет добыт со стенда `<product>-vm-macos` из раздела recovery (`/Volumes/macOS Base System/admin-skipsetup.pkg`):
размер `10 223` B, SHA-256 `dba7c483f3840cb919250c595f2a06151955edd1d7a89ca0a2fd958b7660347d`,
product archive (xar), неподписанный, product id `com.manage-macos.admin-skipsetup`, версия `1.2`.
Образ-источник: `macos-opencore-boot-pkg-a8`.

## Состав пакета (после `xar -xf`)

```
Distribution
admin-skipsetup.pkg/
  Bom
  PackageInfo
  Payload
  Scripts  (gzip+cpio)
    postinstall
    manage-macos-firstboot.sh
    com.manage-macos.firstboot.plist
    com.apple.loginwindow.plist
    tester.plist          # секрет/производная — не сохранён
    shadowhash.b64        # секрет/производная — не сохранён
    kcpassword            # секрет — не сохранён
    authorized_keys       # ключ доступа — не сохранён
```

## Сохранённые несекретные исходники

| Файл | Назначение |
|---|---|
| `Distribution` | product archive: `<product id="com.manage-macos.admin-skipsetup" version="1.2"/>`, choice, `pkg-ref #admin-skipsetup.pkg` |
| `PackageInfo` | component package 1.2: `postinstall-action="none"`, `payload`, `<scripts><postinstall file="./postinstall"/></scripts>` |
| `postinstall` | основной скрипт установки: находит APFS Data-том, создаёт `tester` через `dscl`, задаёт пароль через `dscl -f "$DS" localonly -passwd` из `kcpassword` (декодирование в памяти), настраивает `admin`/`com.apple.access_ssh`, `authorized_keys`, автологин, `kcpassword`, `launchctl enable system/com.openssh.sshd`, ставит firstboot LaunchDaemon, делает обратное чтение и отчёт |
| `manage-macos-firstboot.sh` | скрипт firstboot LaunchDaemon: задаёт пароль при отсутствии `ShadowHashData`, включает SSH/Remote Login, `kickstart` Screen Sharing, проверяет состояние |
| `com.manage-macos.firstboot.plist` | LaunchDaemon `com.manage-macos.firstboot` первого запуска |
| `meta.json` | машиночитаемое описание пакета и состава (восстановлено по распаковке: в `Scripts` 1.2 файла `meta.json` не было) |
| `README.md` | это описание состава |

## Исключено как секреты и производные

| Файл в `Scripts` | Назначение | Причина исключения |
|---|---|---|
| `tester.plist` | plist пользователя `tester` с `ShadowHashData` и `generateduid` | производная пароля (`ShadowHashData`), в репозиторий не кладётся |
| `shadowhash.b64` | base64 бинарного plist `SALTED-SHA512-PBKDF2` | производная пароля `tester_password` |
| `kcpassword` | 36 байт XOR-обфусцированного пароля автологина | содержит обфусцированный пароль |
| `authorized_keys` | публичный SSH-ключ доступа к стенду | ключ доступа, в репозиторий не кладётся |

## Прочее, не скопированное как исходник

- `com.apple.loginwindow.plist` — шаблон с `autoLoginUser=tester`; секретов не содержит, но в перечень сохраняемых исходников не входит.
- `Payload` — пустой payload-архив (gzip+cpio, только каталог `private/tmp`).
- `Bom` — бинарный BOM component-пакета.

Значения секретов не печатались и в репозиторий не попали.
