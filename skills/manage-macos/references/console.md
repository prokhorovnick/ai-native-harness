# Драйвер консоли

Экран и ввод на инстансе macOS идут через noVNC-прокси CloudCore. Драйвер — `scripts/console/console.mjs` (RFB-over-WebSocket).

После установки экран и ввод — Screen Sharing/VNC (мост `macos`, порт 5900); консоль CloudCore нужна в recovery и для разового переключения Screen Sharing в System Settings.

Обозначения статуса: ✅ — проверено на этой платформе (отчёты 04–20); 📄 — взято из спецификации, не проверялось; 📚 — взято из внешних источников, не проверялось.

## Адрес консоли ✅

- Токен консоли: `POST /servers/{id}/action {"os-getVNCConsole": {"type": "novnc"}}`; в ответе внутренний адрес с параметром `path=?token=…`.
- Рабочий публичный адрес WebSocket: `wss://horizon.rocketcloud.ru:6080/websockify?token=<token>`, субпротокол `binary` (проверено драйвером `console.mjs`).

## Команды драйвера ✅

- `capture <файл.png>` — снимок экрана.
- `key <сочетание>` — сочетание клавиш.
- `type <текст>` — набор текста.
- `type-secret <имя_переменной>` — набор значения из `secrets.json` по имени поля; значение наружу не выводится.
- `click <x> <y> [кнопка] [щелчки]` — клик по координатам.
- `wait <секунды>` — пауза.

В исходнике есть также `press`, `cursor`, `clickat`, `rel`, `burst`, `record`; в пилоте использовались `clickat` и `record`.

## Конфигурация ✅

- `~/.config/manage-macos/secrets.json` (0600, в репозиторий не попадает), `config.json` или переменная `MANAGE_MACOS_SERVER_ID`.
- Каталог конфигурации можно переопределить переменной `MANAGE_MACOS_CONFIG_DIR`.
- Токен консоли и значения секретов наружу не выводятся.

## Зависимости ✅ (по файлам сборки)

- `scripts/console/package.json` и `scripts/console/package-lock.json`: `pngjs` 7.0.0, `rfb2` 1.1.0, `ws` 8.23.3.
- 📄 Установка зависимостей из копии в репозитории не выполнялась: в пилоте драйвер запускался из временного каталога офиса. Перед первым запуском в `scripts/console/` нужен `npm ci`.

## Ограничения

- Ввод с клавиатуры через консоль CloudCore (PS/2) на установленной macOS не работает — известный блокер, см. `references/known-issues.md`; команды `key`, `type` и `type-secret` драйвера консоли на установленной машине результата не дают. Экран и ввод после установки — через Screen Sharing/VNC (мост `macos`).
- Указатель — относительный (PS/2): первое событие указателя в новом соединении только привязывает курсор.
- Пикер OpenCore в режиме `External` (OpenCanopy) синтетический ввод не принимает: `click`, `clickat`, `rel+click`, `key Down`, `key Enter` без эффекта 📄 (прогон 2026-12-22). Для установки с консоли собирать образ с `PickerMode=Builtin` — `Down` выбирает «macOS Base System», `Enter` загружает recovery, клавиатура в recovery работает ✔ 📄 (`references/from-scratch.md` §2).
