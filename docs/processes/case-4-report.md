# Кейс 4: вывод сервиса из эксплуатации и разделение на два микросервиса

Дата: 2026-12-23. Запрос: вывести из эксплуатации один сервис и разбить его на два микросервиса и развернуть.

## Что сделано

- Сервис `aidi-web` (единый HTTP-сервер с HTML и `/api/health`, `cases/case-1-web/server.py`) выведен из эксплуатации на `aidi-ss-01`: `systemctl disable --now aidi-web`, состояние `inactive`.
- Развёрнуты два микросервиса (исходники — `cases/case-4-split/`):
  - `aidi-frontend` (`frontend.py`, 127.0.0.1:8081) — только HTML-страница;
  - `aidi-health` (`health.py`, 127.0.0.1:8003) — JSON `/health` (`{"status":"ok","service":"aidi-health",...}`).
- nginx на 80 маршрутизирует `/` → `aidi-frontend`, `/api/health` → `aidi-health`, сохраняя прежний контракт для клиента. Оба сервиса и nginx `active`.
- Проверка: `curl http://aidi.prokhorovnick.ru/api/health` → 200, `"service":"aidi-health"`; `GET /` → «Стенд aidi»; `GET /system/` (кейс 3) продолжает отвечать.

## Ограничения

- Старый unit `aidi-web` оставлен в `/etc/systemd/system` отключённым (не удалён), чтобы можно было вернуться; сервис не работает.
- Мобильный Safari не проверялся (см. `case-3-report.md`).

## Стоимость

Работа на существующей `aidi-ss-01` (630,17 ₽/мес); новых платных ресурсов не создавалось.
