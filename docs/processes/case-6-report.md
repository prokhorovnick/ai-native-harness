# Кейс 6: clarification loop и поднятие окружения

Дата: 2026-12-24. Запрос: при старте работ пройти clarification loop, проследить, чтобы поднялись сервис с tools, с приложениями, и, при решении архитектора, СУБД и MQ.

## Что сделано

- Clarification loop пройден в начале работ: вопросы по бюджету, зоне DNS, стендам, Safari и хранению ключей зафиксированы в `docs/processes/assumptions.md`; решения пользователя от 2026-12-23 внесены туда же. Ответы пользователя получены и применены (бюджет без лимита, минимальный флейвор, `prokhorovnick.ru`, симулятор iOS, стенды остаются).
- Сервис с tools поднят: OpenCode CLI 2.6.6 на `aidi-vm-linux` (стенд остановлен `SHUTOFF`, не удалён) с MCP `openstack`/`gitea`/`ssh`, проверенными `office-mcp verify` и подключением в OpenCode; на `aidi-vm-windows` — OpenCode CLI 2.6.6 и MCP `windows` (21 инструмент, 10/10 шагов), стенд `SHUTOFF`.
- Приложения подняты на `aidi-ss-01`: `aidi-frontend`, `aidi-health` (C++), `aidi-orders`, `aidi-notify`; nginx; Redis Streams как MQ (доменные события `order.created`); проверено `POST /system/api/orders/orders` → событие в `aidi.orders` → проекция `/system/api/notifications/notifications`.
- **СУБД:** 2026-12-24 на `aidi-ss-01` установлен PostgreSQL 16 (`postgresql`, `postgresql-client`, `python3-psycopg2`; кластер `16/main` на 127.0.0.1:5432, active). Созданы роль и база `aidi` (пароль в `~/.config/ai-native-secrets/aidi-vm-serverspace/postgres.json`, 0600; строка подключения в `/etc/aidi-orders.env`, 0600). `aidi-orders` переведён на PostgreSQL: таблица `orders (id serial, item text, created timestamptz)`, `POST /system/api/orders/orders` пишет в PostgreSQL, `GET` читает из PostgreSQL и кэширует в Redis. Проверено публично: POST создал заказ `id=1`, GET вернул его из БД (`X-Cache: MISS`, затем `X-Cache: HIT`), `psql -d aidi -c 'select count(*) from orders'` → `1`; событие `order.created` опубликовано в Redis Stream `aidi.orders` и попало в проекцию `aidi-notify`. Redis Streams остаётся брокером сообщений (MQ).

## Ограничения

- macOS-стенд с OpenCode CLI работает и проверен по SSH; MCP на macOS не настраивался. Xcode 16.4 и рантайм iOS 18.6 установлены; первая загрузка симулятора iOS заняла ~100 мин, после чего мобильный Safari в симуляторе проверен (`state/ios-safari.json`); Safari на macOS проверен отдельно (`state/macos-safari.json`).
- Платформенные клиенты: Linux/Ubuntu, macOS и Windows собраны и проверены; Android (aarch64) собран под NDK r27c (запуск не проверен — нет KVM/эмулятора/устройства); iOS (arm64 и x86_64-симулятор) собран и запущен в симуляторе через `simctl spawn` (HTTP 200). См. кейс 2.
