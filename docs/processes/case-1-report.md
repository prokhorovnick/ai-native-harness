# Кейс 1: веб-приложение с бэкенд-сервисом на поддомене

Дата: 2026-12-23. Запрос пользователя: спроектировать примитивное веб-приложение с бэкенд-сервисом и повесить на произвольный поддомен.

## Результат

- Домен: `http://aidi.prokhorovnick.ru/` (зона `prokhorovnick.ru`, Timeweb Cloud).
- DNS: A-запись `aidi.prokhorovnick.ru → 93.183.72.184`, id 100104365, TTL 600; API Timeweb подтверждает `a_record_ok: true` (`docs/processes/state/timeweb-dns.json`). Это IP отдельной ВМ `aidi-ss-01` (Serverspace, Ubuntu 24.04.4, 1 vCPU / 1 ГБ / 25 ГБ / 50 Мбит/с, 630,17 ₽/мес). Запись изначально указывала на Linux-стенд 31.57.19.251; Linux-стенд после временной остановки застрял в CloudCore `SHUTOFF/powering-on`, поэтому приложение развёрнуто на `aidi-ss-01`.
- Приложение: `cases/case-1-web/server.py` — Python stdlib HTTP-сервер на порту 80, systemd-юнит `aidi-web.service` на ВМ. Маршруты: `GET /` — HTML-страница с кнопкой «Проверить бэкенд»; `GET /api/health` — JSON со статусом, именем хоста и временем UTC.
- Проверка: `curl http://93.183.72.184/api/health` → `{"status":"ok","service":"aidi-web","host":"aidi-ss-01",...}`; `curl --resolve aidi.prokhorovnick.ru:80:93.183.72.184 http://aidi.prokhorovnick.ru/` отдаёт страницу с заголовком «Стенд aidi»; `--resolve ... /api/health` возвращает 200 и JSON. Публичные DoH-кэши на момент проверки ещё отдавали прежний IP 31.57.19.251 (TTL 600), повторная проверка после истечения TTL.

## Что осталось

- Дождаться обновления публичных DNS-кэшей (TTL 600) и подтвердить `aidi.prokhorovnick.ru → 93.183.72.184` через DoH; API уже подтверждает.
- Проверить фактическую страницу в браузере/симуляторе после обновления DNS; Xcode/симулятор iOS на macOS-стенде заблокированы отсутствием Apple ID (см. `cloud-phase-report.md`).
- Кейсы 2+ — не начаты; честный статус — в итоговом отчёте.

## Ресурсы и стоимость

- `aidi-ss-01`: Serverspace, ds1, 1 vCPU, 1 ГБ, 25 ГБ, 50 Мбит/с, цена по `ss.py price` 630,17 ₽/мес (тарификация провайдера 10 мин); ВМ оставлена, не удалялась.
- Linux-стенд `aidi-vm-linux`: остановлен 20:35:33 UTC (не удалён) для соблюдения лимита двух активных ВМ; попытка включения в 21:18 UTC зависла в CloudCore `powering-on`.
- macOS-стенд `aidi-vm-macos`: после установки/перезагрузок завис в CloudCore `HARD_REBOOT/rebooting_hard`; порты закрыты, см. `cloud-phase-report.md`.
