# Константы LLM-прокси

Значения, меняющиеся при переезде (IP фронта, id записей DNS), сверять с `knowledge.md` и свежими списками API.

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
