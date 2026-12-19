# Известные проблемы

**На этой платформе клавиатурный ввод в macOS после установки не работает; причина не установлена.**

Обозначения статуса: ✅ — проверено в пилоте; 📄 — взято из спецификации, не проверялось; 📚 — взято из внешних источников, не проверялось.

## Что проверено ✅

- В меню OpenCore клавиатура работает всегда.
- В recovery 15.6.1 **до установки** клавиатура работает: открывается Terminal (`Ctrl+F2` и стрелки), набираются команды. Проверено в двух конфигурациях: все плагины VoodooPS2 и только клавиатура (DEBUG-сборка 2.3.7).
- После установки клавиатура не работает ни в Setup Assistant, ни в том же recovery 15.6.1 — в обеих конфигурациях.
- Мышь при этом работает (с `VoodooPS2Mouse`).
- В подробном журнале загрузки (`-v`) видны `ApplePS2Controller::start entered…` и `initial commandByte = 47`; строка `Timed out on keyboard input stream` в 81 записанном кадре не найдена.
- В recovery 15.6.1 **после установки** (до первого запуска установленной системы) Terminal открывается мышью, но ввод с клавиатуры не отображается: создать пользователя из recovery нельзя.
- В Setup Assistant меню ввода содержит только `U.S.`, `Other Input Sources` и `Remove Current Input Source`; пункта `Show Keyboard Viewer` нет. В `Other Input Sources` — только раскладки (от `ABC` до `Yoruba`), `Keyboard Viewer` и `Emoji & Symbols` отсутствуют.
- Ввод с клавиатуры в Setup Assistant не доходит: набранный текст на экране выбора страны не меняет выделение. Подсказка «Press Command-Option-F5 to view accessibility options» не кликабельна, сочетание недоступно по той же причине.

## Что проверено и не помогло ✅

- Все плагины VoodooPS2 (Input, Keyboard, Mouse, Trackpad).
- Только `VoodooPS2Keyboard` с DEBUG-сборкой VoodooPS2 2.3.7 (SHA-256 бинарников: контроллер `43c96921…`, клавиатура `b23cc5f4…`).
- `ProvideCurrentCpuInfo=true`.
- Сброс NVRAM через OpenCore.
- Холодный старт (полный `os-stop` / `os-start`).
- Обход Setup Assistant без клавиатуры: оба пути недоступны — ввод в Terminal recovery после установки и экранная клавиатура в Setup Assistant.
- Установка с пакетом `--installpackage` (две попытки): Setup Assistant пропускается, пользователь создаётся через `dscl` и появляется на экране входа, но пароль (`ShadowHashData`) и включение SSH (`disabled.plist`) не записываются — `Operation not permitted` и `eDSPermissionError`. Автологин не срабатывает, SSH закрыт, войти на экране входа нельзя. Подробности — `references/deploy.md`.

Версии, которые в пилоте не подтвердились: конфликт плагинов VoodooPS2 ([bugtracker #965](https://github.com/acidanthera/bugtracker/issues/965)) и сброшенные биты прерываний контроллера ([VoodooPS2 PR #69](https://github.com/acidanthera/VoodooPS2/pull/69)) — с конфигурацией «только клавиатура» результат тот же.

## Чего не делали

- Причину `Operation not permitted` и `eDSPermissionError` при записи `ShadowHashData` и `disabled.plist` не устраняли: попыток установки с пакетом было две, дальше работа остановлена.
- Экранную клавиатуру на экране входа не проверяли; на экране Setup Assistant её нет (проверено).

## Что делать при провале 📚

Из исследования, на этой платформе не проверялось:

- выделенный сервер с KVM (от 14 900 ₽/мес) с QEMU/Proxmox и OSX-KVM;
- облачный Mac (AWS EC2 Mac, от $15,6 за сутки, минимум 24 часа);
- если задача — только сборка и тесты клиентского приложения, машина не нужна: GitHub Actions.

Гипотезы без проверки сюда не записывать.
