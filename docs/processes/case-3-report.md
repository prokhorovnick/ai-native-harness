# Кейс 3: информационная система с бэкендами и брокером (выполнен)

Дата: 2026-12-24. Запрос: спроектировать произвольную информационную систему с клиентским приложением для платформ из кейса 2, тестированием в мобильном Safari и 2–3 бэкенд-приложениями с доменными событиями через брокер сообщений и доставить в кодовую базу.

## Что сделано

- На `aidi-ss-01` развёрнуты: PostgreSQL 16 (127.0.0.1:5432, база `aidi`, таблица `orders`), Redis (`redis-server`, localhost:6379), два Python-бэкенда `aidi-orders` (127.0.0.1:8001, хранит заказы в PostgreSQL, кэширует GET в Redis, публикует событие) и `aidi-notify` (127.0.0.1:8002, проекция из Redis Stream), nginx на 80 с маршрутами `/system/` и `/system/api/...`, исходники — `cases/case-3-system/`.
- Доменное событие: `POST /system/api/orders/orders` создаёт заказ и публикует `order.created` в Redis Stream `aidi.orders`; `aidi-notify` читает поток и отдаёт проекцию `GET /system/api/notifications/notifications`. Проверено: заказ → уведомление в проекции (`stream_id 1798065756429-0`), `redis-cli XLEN aidi.orders`.
- Frontend: `GET /system/` отдаёт HTML-страницу «Информационная система aidi» (создание заказа, просмотр заказов и уведомлений из брокера). Бэкенды и фронтенд работают на одном стенде; код в `cases/case-3-system/`.
- **Мобильный Safari (симулятор iOS 18.6, iPhone 16 Plus, `aidi-vm-macos`):** 2026-12-24 после первой загрузки симулятора (~100 мин) в Safari 18.6 (build 8621.3.11.10.3) открыты и отрисованы обе страницы: `http://aidi.prokhorovnick.ru/` — заголовок «Стенд aidi», кнопка «Проверить бэкенд»; `http://aidi.prokhorovnick.ru/system/` — заголовок «Информационная система aidi», форма «Новый заказ», JSON заказов из PostgreSQL и блок уведомлений из брокера. Доказательства: [`state/ios-safari.json`](state/ios-safari.json), скриншоты [`state/ios-safari-home.png`](state/ios-safari-home.png), [`state/ios-safari-system.png`](state/ios-safari-system.png).

## Что не сделано и почему

- **Safari на macOS:** проверен 2026-12-24 в Safari 18.6 на macOS-стенде `aidi-vm-macos` через `safaridriver` (WebDriver): `http://aidi.prokhorovnick.ru/` открыт, title «Стенд aidi», DOM содержит «Стенд aidi»; это **Safari на macOS, а не мобильный Safari в симуляторе iOS** (`state/macos-safari.json`).
- **Платформы из кейса 2:** клиентские сборки выполнены для Linux/Ubuntu, macOS, Windows, Android (`aarch64-linux-android`) и iOS (`aarch64-apple-ios`, `x86_64-apple-ios`); запуск проверен на Linux/macOS/Windows и в симуляторе iOS (`simctl spawn`, HTTP 200); Android — build-only (нет KVM), iOS-устройство не проверялось. См. `case-2-report.md`.
- **Итог:** кейс 3 выполнен: два бэкенда с PostgreSQL, Redis Streams и доменным событием, nginx-фронтенд, мобильный Safari в симуляторе iOS проверен; ограничение — Android-запуск и реальное iOS-устройство вне проверки.

## Стоимость

Работа на существующей `aidi-ss-01` (Serverspace, 630,17 ₽/мес), новых ресурсов не создавалось.
