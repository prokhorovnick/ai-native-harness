# Кейс 9: рефакторинг бэкенда на C++ и поставка

Дата: 2026-12-24. Запрос: попросить сделать рефакторинг бэкенда на язык C++, доставить код и опубликовать.

## Что сделано

- Микросервис `aidi-health` переписан с Python на C++17 (только stdlib + POSIX sockets): `cases/case-9-cpp/health.cpp`.
- Собран на `aidi-ss-01` (`g++ 13.3.0`, `g++ -O2 -std=c++17`), бинарник `/opt/aidi-split/health-cpp`; systemd-юнит `aidi-health.service` переключён на него (прежний Python-файл оставлен в репозитории и `/opt/aidi-split/health.py`, но не запущен).
- Проверка: `curl http://aidi.prokhorovnick.ru/api/health` → `{"status":"ok","service":"aidi-health-cpp","host":"aidi-ss-01","time":"2026-12-23T22:45:56Z"}`; процесс `health-cpp` активен, nginx-маршрут `/api/health` сохранён. Публичное подтверждение 2026-12-24 07:51:45 UTC: `http://aidi.prokhorovnick.ru/api/health` → `{"status":"ok","service":"aidi-health-cpp","host":"aidi-ss-01","time":"2026-12-24T07:51:45Z"}`.
- Код доставлен в репозиторий `ai-native-harness` (`cases/case-9-cpp/health.cpp`), коммит и тег — в истории; ранее изменения харнесса также опубликованы (кейс 7).

## Ограничения

- Покрыт только бэкенд `aidi-health`; `aidi-orders`/`aidi-notify` остаются на Python. Мобильный Safari в симуляторе iOS 18.6 проверен: `http://aidi.prokhorovnick.ru/` и `/system/` отрисованы (`state/ios-safari.json`); первая загрузка симулятора заняла ~100 мин.

## Стоимость

Работа на существующей `aidi-ss-01` (630,17 ₽/мес); новых платных ресурсов не создавалось.
