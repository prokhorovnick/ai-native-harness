---
name: manage-llm-proxy
description: "Управление LLM-прокси заказчика на Serverspace (схема «стабильный primary + одноразовый фронт» для доступа к AI-моделям через домены claude/openai/googleai/socks5.prokhorovnick.ru): поднять llm-прокси, поднять primary или фронт, вставить токены AI-провайдеров и клиентские ключи, переезд фронта после блокировки, переключить эти домены на новый IP, «доступ к моделям пропал», не работает cli-proxy-api, socks5.prokhorovnick.ru не отвечает, вопросы по dante (SOCKS5) на primary llm-прокси, каталог моделей и find models. Не использовать для других серверов и прокси заказчика (CloudCore и др. — manage-cloudcore), для поддоменов и DNS-записей вне этих четырёх доменов, даже в зоне prokhorovnick.ru (manage-timeweb-domains), и для правки скиллов/ролей харнесса (methodologist)."
---

## Когда использовать

Когда нужно управлять LLM-прокси заказчика на Serverspace (инфраструктура поднята и принята 20.12.2026 — скилл описывает работающую систему): пересоздать фронт («переезд фронта», «РКН заблокировал», «фронт заблокировали»), поднять primary с cli-proxy-api (только если сервера физически не существует — существующий не пересоздавать), вставить или заменить токены AI-провайдеров и клиентские ключи, переключить домены claude/openai/googleai/socks5 на новый IP фронта, разобраться, почему «доступ к моделям пропал», «Claude/OpenAI/Gemini через прокси не работает», «socks5.prokhorovnick.ru не отвечает», вопросы по dante на primary (статус danted, пользователи SOCKS5, смена пароля, `/etc/danted.conf`) — dante перенесён на primary 20.12.2026 и входит в скилл.

## Когда не использовать

- Для других серверов заказчика у CloudCore/HostVDS и прочих хостеров — скилл `manage-cloudcore`.
- Для обычных DNS-задач: поддомены и записи вне четырёх доменов llm-прокси (даже в зоне prokhorovnick.ru), NS-серверы, добавление/удаление домена — скилл `manage-timeweb-domains`.
- Для правки скиллов, ролей и прав харнесса — `methodologist`.

## Константы

| Константа | Значение |
|---|---|
| Домены фронта | `claude.prokhorovnick.ru`, `openai.prokhorovnick.ru`, `googleai.prokhorovnick.ru`, `socks5.prokhorovnick.ru` — все A → IP текущего фронта, TTL 600 |
| A-записи (Timeweb, id) | claude — 99820523, openai — 99820527, googleai — 99820531, socks5 — 99819959; id брать из свежего GET-списка, константы — только ориентир |
| Primary | `kz-llm-primary` (l12s1384609), локация `kz` (Алматы). **IP `78.140.245.159` — НЕИЗМЕНЯЕМ, ПЕРЕСОЗДАНИЕ ЗАПРЕЩЕНО**: никаких delete/recreate primary, любые изменения — на живом сервере (resize CPU/RAM/диска IP сохраняет) |
| Фронт | `nj3-llm-front-<N>`, локация `nj3` (Нью-Джерси), Debian-12.14.0-X64, 1 vCPU / 1024 МБ / 25600 МБ / 50 Мбит/с, `backup: null`. Текущий: `nj3-llm-front` (l13s1384610), IP `188.227.59.163` — **переменная runbook'ов**: меняется при каждом переезде, сверять с `knowledge.md` |
| Резервные локации фронта | `ca` (Торонто), затем `br` (Сан-Паулу); цену сверять `POST /api/v1/servers/price`, порог согласования 900 ₽/мес |
| Цель SOCKS5-проброса | `78.140.245.159:1080` — dante на primary, порт открыт только с IP фронта |
| dante на primary | dante-server 1.4.2, systemd-юнит `danted`, слушает 1080; конфиг `/etc/danted.conf` — client pass только с IP фронта и `127.0.0.1`, прочие block; nftables primary `tcp dport 1080 ip saddr <FRONT_IP>` |
| SOCKS5-креды | логин `integrall` (nologin; до 20.12.2026 вечера — `kzproxy-770858`, переименован по заказу), пароль — у заказчика (не хранится; `KZPROXY_PASS` в хранилище устарел — не применять; при утрате — новый `chpasswd` на primary по значению заказчика) |
| Порты | фронт наружу: 22 (rate-limit), 80, 443, 1080; primary наружу: 22 (админ), 8317 и 1080 — только с IP фронта |
| Сертификат primary | self-signed CN `primary.llm.internal`, `/etc/cli-proxy-api/tls/primary.{crt,key}`; публичный `primary.crt` копируется на каждый новый фронт в `/etc/nginx/tls/` |
| Сертификат фронта | Let's Encrypt `--cert-name llm-proxy`, три имени (SAN), `/etc/letsencrypt/live/llm-proxy/`; продление штатное `certbot renew`; при переезде не переносится — перевыпускается |
| Конфиги фронта | `/etc/nginx/nginx.conf` (stream-блок 1080), `/etc/nginx/conf.d/llm-http.conf` (:80), `/etc/nginx/conf.d/llm-443.conf` (:443) |
| cli-proxy-api на primary | порт 8317, native TLS, systemd-юнит `cli-proxy-api`, конфиг `/etc/cli-proxy-api/config.yaml` (формат v8), auth-dir `/var/lib/cli-proxy-api/auths`, Management API выключен; установлен v8.1.33 (sha256 — в `knowledge.md`); клиентский ключ принимает в заголовках `Authorization: Bearer`, `x-api-key`, `x-goog-api-key` |
| Каталог моделей (подписка ChatGPT) | `/v1/models` — агрегат всех групп провайдеров; после удаления плейсхолдеров claude/gemini (21.12.2026) — 21 модель OpenAI-семейства (20 gpt-5.6/6.x + `codex-auto-review`); рабочие chat-имена — 12 моделей: `gpt-5.6-luna/sol/terra`, `gpt-6-astra`, `gpt-6-chat-thinking`, `gpt-6-luna/sol`, `gpt-6.1-sol/terra`, `gpt-6.2-astra/sol`, `gpt-6.3-astra` (имена из ChatGPT-бэкенда, НЕ из доков platform.openai.com); `gpt-image-*` — генерация картинок, не для chat |
| API Serverspace | `https://api.serverspace.ru`, заголовок `X-API-KEY`; ключ `SERVERSPACE_TOKEN` — в проектной секции хранилища офиса |
| API Timeweb | `https://api.timeweb.cloud`, заголовок `Authorization: Bearer`; ключ `REGISTRAR_TOKEN` — user-секция; домен `prokhorovnick.ru` |
| SSH-ключ проекта | id 58694 (`llm-proxy-ed25519`); приватная часть `~/.cache/opencode/keys/llm-proxy-ed25519` на офисной машине (не в репозитории) |
| Знание | после каждого изменения IP (primary — только при создании; фронт — при каждом переезде) обновить факт и дату в `knowledge.md` |

## Правила безопасности

- Значения токенов (провайдерские, клиентские, пароли dante) не печатать в чат, артефакты, задачи и файлы проекта — только имена ключей и переменных.
- `SERVERSPACE_TOKEN` лежит в проектной секции хранилища офиса, `office-key.mjs` (скилл `manage-openchamber`) её не читает — читать раннером проектных секретов `skills/manage-openchamber/scripts/project-office-key.mjs` (запуск из каталога проекта). `REGISTRAR_TOKEN` — обычный `office-key`. Значение подставляется в env команды, не в аргументы; раннера нет — фиксировать блокер в отчёте, хранилище (`opencode.db`, `opencode.jsonc`, `~/.config/opencode/**`) напрямую не читать.
- Тела запросов с секретами — файлами (`--data @файл`): JSON-тело curl с токеном в двойных кавычках ломается экранированием. Вставка конфигов на серверы — файлами через stdin (`ssh 'cat > файл' < локальный_файл`).
- В логах nginx/cli-proxy-api секретов нет по конфигурации; перед вставкой вывода логов в чат — просмотреть на предмет ключей.
- Старый фронт при переезде гасить удалением через API (`DELETE /api/v1/servers/{id}`) — оплата прекращается только удалением.
- **IP primary не меняется никогда**: никаких delete/recreate primary; любые изменения — на живом сервере.
- Правила файрвола primary для 8317 и 1080 (`ip saddr <FRONT_IP>`) обновлять строго на шаге 4 runbook'а переезда; не оставлять открытыми «на время» всему миру.

## Действия

### 1. Поднять основной сервер (primary)

Primary поднят и принят 20.12.2026 (константы выше). Действие — только если сервера физически не существует (утерян вне скилла) и PM заказал новое поднятие; пересоздание существующего запрещено.

1. Проверить в `knowledge.md`, что primary отсутствует; запросить у PM недостающее: `SERVERSPACE_TOKEN` (раннер проектных секретов), админ-IP для nftables.
2. SSH-ключ: `POST /api/v1/ssh-keys` (если id ещё нет) — взять id.
3. Цена: `POST /api/v1/servers/price` с телом `{"location_id":"kz","image_id":"Debian-12.14.0-X64","cpu":1,"ram_mb":1024,"volumes":[{"size_mb":25600}],"networks":[{"bandwidth_mbps":30}]}`; дороже 900 ₽/мес — стоп, вопрос PM.
4. Создать: `POST /api/v1/servers` с полями `location_id, image_id, cpu, ram_mb, volumes, networks, name:"kz-llm-primary", applications:[], tags:[], backup:null, ssh_key_ids:[<id>]` → `task_id` → `GET /api/v1/tasks/{task_id}` → `server_id` → `GET /api/v1/servers/{server_id}` → IP.
5. Bootstrap по SSH файлами через stdin (`server_init_script` не использовать — искажается): nftables (22 с админ-IP; правило 8317 закомментировано до появления фронта); пользователь и каталоги `cliproxy` (`/etc/cli-proxy-api` 0700, `/var/lib/cli-proxy-api/auths`); бинарник релиза CLIProxyAPI (linux amd64) с sha256 в `/usr/local/bin/cli-proxy-api`; self-сертификат CN `primary.llm.internal`; unit `cli-proxy-api.service`; `config.yaml` (v8) с плейсхолдерами токенов.
6. `systemctl enable --now cli-proxy-api`; проверка локально: `curl -sk https://127.0.0.1:8317/v1/models -H "Authorization: Bearer <CLIENT_KEY>"` — каталог моделей.
7. **Зафиксировать IP primary в `knowledge.md` с пометкой «неизменяем, пересоздание запрещено».**
8. Дальше: действие 2 (токены), затем действие 3 (фронт и домены).

### 2. Вставить токены провайдеров и клиентские ключи

1. Получить от PM: токены `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, клиентские ключи `CLIENT_KEY_*` (значения не в чат — файлом/переменными).
2. По SSH на primary заменить плейсхолдеры в `/etc/cli-proxy-api/config.yaml`: `access.api-keys` ← клиентские; группы `api-keys.claude` / `api-keys.codex` / `api-keys.gemini` ← провайдерские (базовые URL групп сверить с `config.example.yaml` актуальной версии репозитория CLIProxyAPI).
3. `systemctl restart cli-proxy-api`; приёмка: `curl -sk https://127.0.0.1:8317/v1/models -H "Authorization: Bearer <CLIENT_KEY>"` — 200 и модели всех трёх групп. Нюанс: присутствие моделей группы в каталоге не доказывает валидность токена (плейсхолдер тоже регистрирует группу — см. «Каталог моделей»); приёмку дополнять реальным вызовом модели. Модели группы нет — группа не заполнена или токен невалиден: `journalctl -u cli-proxy-api -n 50` (вывод чистить от значений). Ориентир счётчиков: с плейсхолдерами группы claude/gemini регистрируют по 1 креденциалу, codex — 0; после вставки реальных токенов счётчики в журнале растут.
4. Отчёт PM: какие группы заполнены (имена, без значений), что осталось.

### 3. Поднять фронт и домены

1. Цена: `POST /api/v1/servers/price` (локация `nj3`, канал 50; недоступна — `ca`, затем `br`); порог 900 ₽/мес.
2. Создать сервер (как действие 1, шаг 4, но `name:"nj3-llm-front-<N>"`, `bandwidth_mbps":50`) → IP фронта.
3. Bootstrap по SSH файлами через stdin: пакеты `nginx` (+`libnginx-mod-stream`), `certbot`, `nftables`; конфиги nginx по путям из констант (stream 1080 → `78.140.245.159:1080` — dante на primary; http-блок :80 для certbot и 301; 443-сервер закомментирован); `primary.crt` с primary → `/etc/nginx/tls/`; nftables фронта: 22 `limit rate 6/minute burst 12 packets` (limit ДО accept), 80/443/1080 accept.
4. До DNS: стартовать nginx только со stream-блоком — `nginx -t && systemctl start nginx` (1080 уже работает).
5. Открыть 8317 и 1080 на primary для IP фронта: правка `/etc/nftables.conf` (оба правила `ip saddr <FRONT_IP>`), `nft -f /etc/nftables.conf`; проверка с фронта: `curl -k https://<PRIMARY_IP>:8317/ -o /dev/null -w '%{http_code}'` — HTTP-код (4xx годится), не timeout; `nc -vz <PRIMARY_IP> 1080` — succeeded.
6. DNS (Timeweb, `REGISTRAR_TOKEN` через office-key; тела — файлами): `GET /api/v2/domains/prokhorovnick.ru/dns-records` — есть ли имя в списке. Нет записи — `POST /api/v1/domains/prokhorovnick.ru/dns-records` телом `{"type":"A","value":"<FRONT_IP>","subdomain":"<имя>","ttl":600}` (поддомен создаётся автоматически; явный POST поддомена потом даёт 409 already exists). Есть — `PATCH /api/v2/domains/<fqdn>/dns-records/{id}` телом `{"type":"A","value":"<FRONT_IP>","ttl":600}`. **Поле `subdomain` в телах v2 запрещено (400).** id — из свежего списка.
7. Дождаться DNS (`dig +short <имя> @dns.google` и `@1.1.1.1`; кэши до 600 с); выпустить сертификат: `certbot certonly --webroot -w /var/www/html -d claude.prokhorovnick.ru -d openai.prokhorovnick.ru -d googleai.prokhorovnick.ru --cert-name llm-proxy`; раскомментировать 443-сервер; `nginx -t && systemctl reload nginx`.
8. Приёмка: по каждому из трёх доменов запрос с клиентским ключом (ступени 2 и 5 действия 5), SOCKS5 через `socks5.prokhorovnick.ru:1080`; зафиксировать IP фронта и дату в `knowledge.md`.

### 4. Переехать на новый фронт (блокировка)

Триггер: домены/socks5 недоступны, IP фронта в блок-листах при живом сервере (подтверждение — действие 5). Итог: новый фронт с новым IP, клиенты ничего не меняют. Ориентир времени ~15 минут; каждый шаг завершать проверкой из действия 5. Порядок шагов важен: файрвол primary — **до** переключения DNS; старый фронт удаляется **последним**.

| Шаг | Действие | Проверка |
|---|---|---|
| 0 | Диагностика подтвердила блокировку (действие 5) | — |
| 1 | Создать новый фронт: `POST /api/v1/servers/price` (≤ 900 ₽/мес) → `POST /api/v1/servers` (`name:"nj3-llm-front-<N+1>"`, nj3, 50 Мбит/с, `backup:null`, `ssh_key_ids`) → task → server_id → IP | `GET /api/v1/servers/{id}` отвечает, IP получен |
| 2 | Bootstrap нового фронта по SSH файлами через stdin: nginx + certbot + nftables, конфиги, `primary.crt` с primary, файрвол | `nginx -t` без ошибок |
| 3 | Стартовать nginx без 443-сервера (сертификата ещё нет): stream-блок (1080) уже работает | `nc -vz <NEW_IP> 1080` с мира |
| 4 | **До переключения DNS** открыть 8317 и 1080 новому фронту на primary: в `/etc/nftables.conf` заменить `<OLD_FRONT_IP>` → `<NEW_FRONT_IP>` в обоих правилах (8317, 1080), `nft -f /etc/nftables.conf` | с нового фронта `curl -k https://<PRIMARY_IP>:8317/ -o /dev/null -w '%{http_code}'` — HTTP-код, не timeout; `nc -vz <PRIMARY_IP> 1080` — succeeded |
| 5 | Переключить 4 A-записи на `<NEW_IP>`: PATCH по id из свежего GET-списка, `{"type":"A","value":"<NEW_IP>","ttl":600}` — без `subdomain` | GET-список показывает `<NEW_IP>` |
| 6 | Дождаться распространения (≤ 600 с, `dig +short @dns.google`); выпустить сертификат на новом фронте; раскомментировать 443; `nginx -t && systemctl reload nginx` | `curl` по доменам — HTTP-код (ступень 2 действия 5) |
| 7 | Приёмка по действию 5 — всё зелёное с нового фронта | ступени 1–6 зелёные |
| 8 | Погасить старый фронт последним: `DELETE /api/v1/servers/<OLD_SERVER_ID>` → task | `GET /api/v1/servers` не содержит старый |
| 9 | Зафиксировать новый IP фронта и дату в `knowledge.md` | — |

- Сертификат не переносится — перевыпускается на новом фронте после переключения DNS.
- Откат на любом шаге до 8: старый фронт ещё жив — вернуть A-записи на `<OLD_FRONT_IP>` и правило файрвола primary; простой = TTL 600 (~10 мин).

### 5. Диагностика «доступ пропал»

Порядок — от клиента к провайдеру: DNS → фронт TCP/TLS → SOCKS5 → primary → авторизация → токены. Не спускаться ниже зелёной ступени; по красной ступени — вердикт («DNS ок; фронт ок; primary 8317 drop → правило файрвола устарело после переезда») и план из последнего столбца. Токены в командах — из переменных; вывод логов чистить от значений.

| # | Ступень | Команда (с машины админа) | Зелёный критерий | Красный — вердикт и план |
|---|---|---|---|---|
| 1 | DNS | `dig +short claude.prokhorovnick.ru @dns.google` | IP текущего фронта из `knowledge.md` | IP не тот — сверить записи Timeweb (GET v2, действие 3 шаг 6); IP заблокирован при живом сервере — действие 4 |
| 2 | Фронт TCP/TLS | `curl -sS -o /dev/null -w '%{http_code}\n' https://claude.prokhorovnick.ru/v1/models` | любой HTTP-код (401/403/404/200) — TLS и релей живы | timeout/refused — ssh на фронт: `nginx -t`, `systemctl status nginx`, `journalctl -u nginx -n 50`; сервер жив, IP в блок-листе — действие 4 |
| 3 | SOCKS5 | `curl -x socks5h://<user>:<pass>@socks5.prokhorovnick.ru:1080 https://example.com -sS -o /dev/null -w '%{http_code}\n'` | 200 (exit — IP primary `78.140.245.159`) | 401 — креды dante: пароль у заказчика (`KZPROXY_PASS` в хранилище устарел — не применять), применить `chpasswd` на primary по его значению (значения не печатать); timeout — `ss -tlnp \| grep 1080` на фронте, `nc -vz 78.140.245.159 1080` с фронта (1080 на primary открыт только с IP фронта) |
| 4 | Primary: сервис/файрвол/пиннинг | с фронта: `curl -k https://<PRIMARY_IP>:8317/v1/models -H "Authorization: Bearer <CLIENT_KEY>" -o /dev/null -w '%{http_code}\n'` | 200 | refused/timeout — ssh primary: `systemctl status cli-proxy-api`, `journalctl -u cli-proxy-api -n 50`; локально на primary `curl -sk https://127.0.0.1:8317/...`: локально 200, с фронта нет → правило nftables primary устарело после переезда (действие 4, шаг 4) или сменился `primary.crt` (скопировать новый на фронт) |
| 5 | Авторизация клиента | ступень 4 без ключа → ожидаем 401; с ключом → 200 | 200 с ключом, 401 без | 401 с «правильным» ключом — ключ не из `access.api-keys`: добавить в конфиг, `systemctl restart cli-proxy-api` |
| 6 | Токены провайдеров | запрос модели через фронт с реальным телом (`.../v1/chat/completions`) | ответ модели / стрим | 401/403 от провайдера — токен протух/исчерпан: заменить в конфиге primary (действие 2); 429 — квоты провайдера; ошибок нет, но модели нет в `/v1/models` — группу не заполнили (действие 2); модель в каталоге есть, но upstream отклоняет — «мёртвая» модель-плейсхолдер или невалидный токен группы (см. «Каталог моделей») |

Два самых частых исхода: «IP фронта в блок-листе» → действие 4; «с локального primary 200, с фронта timeout» → правило nftables primary или сменившийся `primary.crt`.

## Каталог моделей и find models

- Каталог `/v1/models` агрегирует модели всех групп провайдеров; группа попадает в каталог при ≥1 креденциале — даже плейсхолдере. **Модель в каталоге ≠ рабочая модель**: модели группы с плейсхолдером «мёртвые» — направление работает, upstream отклоняет, дословные ошибки api.anthropic.com / generativelanguage.googleapis.com ретранслируются клиенту.
- Имена моделей подписки ChatGPT приходят из ChatGPT-бэкенда и НЕ совпадают с доками platform.openai.com — они настоящие (проверено вызовами 200). Рабочий chat-набор и полный список — в константах.
- OpenCode-провайдер `prokhorovnick` (см. `knowledge.md`, «Serverspace — LLM-прокси»): конфиг без статических моделей (baseURL + ключ из credential store); модели заказчик добавляет сам через «find models».
- Механика find models: кнопка → `GET {baseURL}/models` с ключом из credential store → выбор → «Add selected» дописывает модели в `providers.<id>.models` в `opencode.jsonc`. Конфиг обязан быть записываемым владельцем (600; режим 444 даёт «configuration is read-only» и блокирует сохранение).
- Ключ провайдера — клиентский ключ прокси: заказчик использует свой sk-токен OpenAI (добавлен в `access.api-keys` cli-proxy-api); сгенерированный служебный ключ тоже действует.

## Правила

- Каждое изменение начинать чтением API: сервер существует? запись DNS существует? — id из свежего списка, не по памяти.
- После каждого фактического изменения — проверка и запись в `knowledge.md` (IP, дата, имена серверов).
- Цена до создания — всегда `POST /api/v1/servers/price`; дороже 900 ₽/мес — вопрос PM.
- Имена серверов — `kz-llm-primary`, `nj3-llm-front-<N>` (N растёт с переездами).
- Диск кратен 10 ГБ, минимум 25 ГБ (в константах — 25600 МБ); в `backup` при создании передавать `null` (keep-правила API отвергает как «включённые»).
- `server_init_script` не использовать — искажается; минимальный bootstrap по API + досборка по SSH файлами через stdin.
- `limit` в nftables писать ДО `accept` — после терминального `accept` statement даёт ошибку «Statement after terminal statement».
- Токен хостера/регистратора читать отдельной командой до запроса; чтение в одной строке с curl — в заголовок уходит пустое значение и API отвечает 401.
- API Serverspace периодически отвечает 401 на валидный ключ окнами 1–5 минут — ретраи с паузой 3–10 с; 403 — нет разрешения у ключа.
- Скрипты для запуска класть в `$HOME/.cache` офисной машины (`/tmp` noexec); данные можно в `/tmp/opencode`.
- POST/PATCH v2 Timeweb — без поля `subdomain`; создание новой записи — v1 POST с `subdomain` в теле.
- Модель в `/v1/models` не доказывает работу токена группы — плейсхолдер тоже регистрирует группу; приёмку и диагностику дополнять реальным вызовом модели.

## Ограничения

- Не создавать и не менять ничего вне Serverspace-проекта llm-прокси и четырёх доменов из констант; прочие DNS-задачи — `manage-timeweb-domains`.
- Не пересоздавать primary (IP неизменяем), не включать Management API cli-proxy-api, не ослаблять правила 8317 и 1080 на primary — кроме явного шага 4 runbook'а переезда.
- Не печатать и не сохранять значения токенов, ключей и паролей (пароль dante — у заказчика; `KZPROXY_PASS` в хранилище устарел).
- Не править скиллы, роли и права харнесса — `methodologist`.
