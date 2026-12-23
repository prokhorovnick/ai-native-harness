# Поднять фронт и переключить домены

Цель: фронт `nj3-llm-front-<N>` работает, четыре домена указывают на его IP, сертификат выпущен.

Предусловия: primary поднят, токены вставлены; решение designer; ключи `SERVERSPACE_TOKEN` и `REGISTRAR_TOKEN`; `primary.crt` доступен с primary.

Входные данные: имя фронта, локация (`nj3`, резерв `ca`, затем `br`), канал 50 Мбит/с, id SSH-ключа, IP фронта, id записей DNS.

### Шаг 1. Посчитать цену фронта

- Предусловие: локация выбрана.
- Команда: `python3 skills/infra/infra-serverspace/scripts/ss.py --version ru price --location nj3 --image Debian-12.14.0-X64 --cpu 1 --ram-mb 1024 --disk-mb 25600 --bandwidth-mbps 50`
- Ожидается: `price=<сумма>`.
- Проверка: не выше 900 ₽/мес.
- Если не так: дороже — вопрос PM; локация недоступна — `ca`, затем `br`.
- Повторный запуск: безопасен.

### Шаг 2. Создать фронт

- Предусловие: шаг 1 прошёл.
- Команда: `python3 skills/infra/infra-serverspace/scripts/ss.py --version ru create --name nj3-llm-front-<N> --location nj3 --image Debian-12.14.0-X64 --cpu 1 --ram-mb 1024 --disk-mb 25600 --bandwidth-mbps 50 --ssh-key-id <id> --prefix nj3-llm-front- --wait 600`
- Ожидается: `id`, `state=Active`, `ipv4=<FRONT_IP>`.
- Проверка: `server --id <id>` показывает `Active`.
- Если не так: код 3 — фронт с таким именем есть, взять его IP; ошибка API — `infra-serverspace/references/api.md`.
- Повторный запуск: дубль не создаётся.

### Шаг 3. Bootstrap фронта по SSH

- Предусловие: SSH отвечает.
- Команда: файлами через stdin установить `nginx` (+`libnginx-mod-stream`), `certbot`, `nftables`; конфиги nginx по путям из `references/constants.md` (stream 1080 → `78.140.245.159:1080`; http-блок :80 для certbot и 301; 443-сервер закомментирован); `primary.crt` с primary → `/etc/nginx/tls/`; nftables фронта: 22 `limit rate 6/minute burst 12 packets` (limit ДО accept), 80/443/1080 accept.
- Ожидается: `nginx -t` без ошибок.
- Проверка: `nginx -t` возвращает 0.
- Если не так: ошибка конфига — исправить до старта.
- Повторный запуск: повторная передача файлов перезаписывает их.

### Шаг 4. Запустить nginx со stream-блоком

- Предусловие: шаг 3 прошёл; DNS ещё не переключён.
- Команда: `nginx -t && systemctl start nginx`
- Ожидается: nginx работает, порт 1080 слушается.
- Проверка: `ss -tlnp | grep 1080` на фронте.
- Если не так: `journalctl -u nginx -n 50`.
- Повторный запуск: безопасен.

### Шаг 5. Открыть 8317 и 1080 на primary для IP фронта

- Предусловие: IP фронта известен.
- Команда: на primary правка `/etc/nftables.conf` (оба правила `ip saddr <FRONT_IP>`), `nft -f /etc/nftables.conf`.
- Ожидается: с фронта `curl -k https://<PRIMARY_IP>:8317/ -o /dev/null -w '%{http_code}'` — HTTP-код (4xx годится), не timeout; `nc -vz <PRIMARY_IP> 1080` — succeeded.
- Проверка: обе команды с фронта успешны.
- Если не так: правила не применились — `nft list ruleset`; не открывать порты всему миру.
- Повторный запуск: повторное применение безопасно.

### Шаг 6. Переключить DNS

- Предусловие: шаг 5 прошёл.
- Команда: `GET /api/v2/domains/prokhorovnick.ru/dns-records` — есть ли имя в списке. Нет записи — `POST /api/v1/domains/prokhorovnick.ru/dns-records` телом `{"type":"A","value":"<FRONT_IP>","subdomain":"<имя>","ttl":600}` (поддомен создаётся автоматически; явный POST поддомена потом даёт 409 already exists). Есть — `PATCH /api/v2/domains/<fqdn>/dns-records/{id}` телом `{"type":"A","value":"<FRONT_IP>","ttl":600}`. Поле `subdomain` в телах v2 запрещено (400). id — из свежего списка.
- Ожидается: GET-список показывает `<FRONT_IP>` у всех четырёх имён.
- Проверка: чтение списка записей.
- Если не так: 400 — убрать `subdomain` из тела v2; id устарел — взять из свежего списка.
- Повторный запуск: PATCH по свежему id безопасен.

### Шаг 7. Дождаться DNS и выпустить сертификат

- Предусловие: записи переключены.
- Команда: `dig +short <имя> @dns.google` и `@1.1.1.1` (кэши до 600 с); затем `certbot certonly --webroot -w /var/www/html -d claude.prokhorovnick.ru -d openai.prokhorovnick.ru -d googleai.prokhorovnick.ru --cert-name llm-proxy`; раскомментировать 443-сервер; `nginx -t && systemctl reload nginx`.
- Ожидается: DNS отдаёт IP фронта; сертификат выпущен; nginx перезагружен.
- Проверка: `curl` по доменам возвращает HTTP-код.
- Если не так: DNS не распространился — ждать до 600 с; certbot не прошёл — проверить :80 и записи.
- Повторный запуск: `certbot` повторно безопасен.

### Шаг 8. Приёмка и запись

- Предусловие: шаг 7 прошёл.
- Команда: по каждому из трёх доменов запрос с клиентским ключом (ступени 2 и 5 `references/diagnostics.md`), SOCKS5 через `socks5.prokhorovnick.ru:1080`; записать IP фронта и дату в `knowledge.md`.
- Ожидается: ступени диагностики зелёные.
- Проверка: `references/diagnostics.md`, ступени 1–6.
- Если не так: красная ступень — вердикт и план из таблицы.
- Повторный запуск: безопасен.

Критерий готовности: домены отвечают, SOCKS5 работает, IP фронта записан в знании, шаг плана отмечен.
