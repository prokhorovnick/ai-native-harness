# Кейс 3: информационная система с бэкендами и брокером (частично)

Дата: 2026-12-24. Запрос: спроектировать произвольную информационную систему с клиентским приложением для платформ из кейса 2, тестированием в мобильном Safari и 2–3 бэкенд-приложениями с доменными событиями через брокер сообщений и доставить в кодовую базу.

## Что сделано

- На `aidi-ss-01` развёрнуты: PostgreSQL 16 (127.0.0.1:5432, база `aidi`, таблица `orders`), Redis (`redis-server`, localhost:6379), два Python-бэкенда `aidi-orders` (127.0.0.1:8001, хранит заказы в PostgreSQL, кэширует GET в Redis, публикует событие) и `aidi-notify` (127.0.0.1:8002, проекция из Redis Stream), nginx на 80 с маршрутами `/system/` и `/system/api/...`, исходники — `cases/case-3-system/`.
- Доменное событие: `POST /system/api/orders/orders` создаёт заказ и публикует `order.created` в Redis Stream `aidi.orders`; `aidi-notify` читает поток и отдаёт проекцию `GET /system/api/notifications/notifications`. Проверено: заказ → уведомление в проекции (`stream_id 1798065756429-0`), `redis-cli XLEN aidi.orders`.
- Frontend: `GET /system/` отдаёт HTML-страницу «Информационная система aidi» (создание заказа, просмотр заказов и уведомлений из брокера). Бэкенды и фронтенд работают на одном стенде; код в `cases/case-3-system/`.

## Что не сделано и почему

- **Safari на macOS:** проверен 2026-12-24 в Safari 18.6 на macOS-стенде `aidi-vm-macos` через `safaridriver` (WebDriver): `http://aidi.prokhorovnick.ru/` открыт, title «Стенд aidi», DOM содержит «Стенд aidi»; это **Safari на macOS, а не мобильный Safari в симуляторе iOS** (`state/macos-safari.json`).
- **Мобильный Safari (симулятор iOS):** 2026-12-24 Apple ID вход через `xcodes` + 2FA выполнен, Xcode 16.4 (16F6) и рантайм iOS 18.6 (22G86) установлены, но первая загрузка симулятора на `aidi-vm-macos` зависла на Apple logo ~95% (>24 мин; попытки erase/reboot/новый девайс не помогли), `simctl openurl`/`spawn` не отработали. Мобильный Safari в симуляторе **не проверен**; факты и скриншот — [`state/ios-simulator-blocker.json`](state/ios-simulator-blocker.json), [`state/ios-simulator-stuck.png`](state/ios-simulator-stuck.png).
- **Платформы из кейса 2:** клиентские сборки выполнены и проверены для Linux/Ubuntu, macOS и Windows; iOS и Android не собраны/не проверены (iOS — нет Xcode/iOS SDK, Android — нет SDK/NDK/эмулятора; см. `case-2-report.md`).
- Это частичный результат: серверная часть с брокером и доменными событиями подтверждена, мобильная проверка — нет.

## Стоимость

Работа на существующей `aidi-ss-01` (Serverspace, 630,17 ₽/мес), новых ресурсов не создавалось.
