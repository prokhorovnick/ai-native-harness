# Среда сборки на стенде `<product>-vm-windows`

Раннер и «сердцебиение» описаны в `infra-stand/references/runner.md`; ниже — тулчейн Windows-стенда (MSVC), его `runner.envs` и сборка.

Сборка на этом стенде — только Windows; остальные платформы собираются на своих стендах ✅.

## Тулчейн (✅)

| Компонент | Факт | Статус |
|---|---|---|
| Rust | 1.100.1 MSVC: `RUSTUP_HOME=<каталог инструментов>\rustup`, `CARGO_HOME=<каталог инструментов>\cargo`; тулчейн закреплён `RUSTUP_TOOLCHAIN=1.100.1-x86_64-pc-windows-msvc` в `runner.envs` | ✅ |
| Node.js | v26.15.1, `<каталог инструментов>\node` — нужен раннеру для JS-действий | ✅ |
| git | Git for Windows 2.56.1, `C:\Program Files\Git` | ✅ |
| Компилятор C++ | MS C++ Build Tools, `<каталог инструментов>\vs-buildtools`, toolset 14.44; сборка идёт через `vcvars64.bat` (путь — в `MSVC_VCVARS`) | ✅ |

- 📄 Плагины Flutter на Windows требуют заголовки ATL: `flutter_secure_storage_windows 3.1.2`, файл `windows/flutter_secure_storage_windows_plugin.cpp`, строка 6 — `#include <atlstr.h>`; в рабочую нагрузку «Desktop development with C++» ATL не входит. В манифесте VS 17.x нет ID `VC.ATL` и `VC.ATL.AtlServer`. Рабочий компонент — `Microsoft.VisualStudio.Component.VC.14.29.16.11.ATL` (под свежий toolset — `VC.14.30.17.0.ATL`).

## `runner.envs` (✅)

```
PATH=<каталог инструментов>\cargo\bin;<каталог инструментов>\node;C:\Program Files\Git\cmd;C:\Windows\system32;C:\Windows;C:\Windows\System32\Wbem;C:\Windows\System32\WindowsPowerShell\v1.0;C:\Windows\System32\OpenSSH
RUSTUP_HOME=<каталог инструментов>\rustup
CARGO_HOME=<каталог инструментов>\cargo
CARGO_TARGET_DIR=<каталог инструментов>\target
RUSTUP_TOOLCHAIN=1.100.1-x86_64-pc-windows-msvc
MSVC_VCVARS=<каталог инструментов>\vs-buildtools\VC\Auxiliary\Build\vcvars64.bat
```

Политика PowerShell на стенде — `RemoteSigned`; была `Restricted` — при ней сборка шла, а упаковка артефакта падала ✅.

## Сборка и артефакты (✅)

- Скрипт репозитория: `scripts/build-windows.ps1`.
- Релиз тега `v0.1.0`: 6 джоб зелёных; артефакт `*-release` для windows — 6,1 МБ; срок 90 дней. Проверочная сборка MR #1 — артефакты `<приложение>-windows-v0.1.0-check`.

**Не проверено / не определено (📄):** вид установщика (установщик не собирался, артефакт — результат `build-windows.ps1`); отмена задания через API в Gitea 1.27.3 недоступна; повторные замеры на большом проекте; пороги свободного места и правила чистки кэшей.

## Платформенные проверки готовности

| Что | Статус |
|---|---|
| Пользователь `ci` без прав администратора | ✅ `net user ci` |
| Задача `gitea-runner-ci-windows` создана, `AtStartup`, `RunLevel Limited`, от `ci` | ✅ |
| Авто-выключение не изменено (30 минут) | ✅ |
| Тулчейн стека Slint установлен, версии сверены (Rust 1.100.1 MSVC, Node v26.15.1, VS Build Tools 14.44) | ✅ |

## Платформенные правила

- Не делать ставку на Store, winget, WSL2, Hyper-V и Windows-контейнеры: на этом стенде их нет, сборка идёт на хосте.
- 📄 Установщик VS на неизвестный ID компонента выходит с кодом 0 — проверять наличие заголовка (`atlstr.h` в каталоге VC ATLMFC), а не код возврата.
- 📄 Файлы, скачанные на стенде через прокси, проверять по содержимому: вместо ключа, скрипта или MSI может прийти ответ прокси (в прогоне 22.12.2026 в `administrators_authorized_keys` записался 318-байтовый HTTP-ответ вместо ключа — SSH по ключу не работал).