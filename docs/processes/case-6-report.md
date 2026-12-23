# Кейс 6: clarification loop и поднятие окружения

Дата: 2026-12-23. Запрос: при старте работ пройти clarification loop, проследить, чтобы поднялись сервис с tools, с приложениями, и, при решении архитектора, СУБД и MQ.

## Что сделано

- Clarification loop пройден в начале работ: вопросы по бюджету, зоне DNS, стендам, Safari и хранению ключей зафиксированы в `docs/processes/assumptions.md`; решения пользователя от 2026-12-23 внесены туда же. Ответы пользователя получены и применены (бюджет без лимита, минимальный флейвор, `prokhorovnick.ru`, симулятор iOS, стенды остаются).
- Сервис с tools поднят: OpenCode CLI 2.6.6 на `aidi-vm-linux` (стенд остановлен `SHUTOFF`, не удалён) с MCP `openstack`/`gitea`/`ssh`, проверенными `office-mcp verify` и подключением в OpenCode; на `aidi-vm-windows` — OpenCode CLI 2.6.6 и MCP `windows` (21 инструмент, 10/10 шагов), стенд `SHUTOFF`.
- Приложения подняты на `aidi-ss-01`: `aidi-frontend`, `aidi-health` (C++), `aidi-orders`, `aidi-notify`; nginx; Redis Streams как MQ (доменные события `order.created`); проверено `POST /system/api/orders/orders` → событие в `aidi.orders` → проекция `/system/api/notifications/notifications`.
- СУБД: отдельная СУБД архитектором не выбиралась для демо-системы; используется Redis Streams (MQ) и in-memory/Redis-кэш. Это ограничение, не полноценная СУБД.

## Ограничения

- macOS-стенд с OpenCode CLI/MCP не сдан (установка/пакет); мобильный Safari не проверялся (Xcode/Apple ID).
- Платформенные приложения для iOS/Android отсутствуют.
