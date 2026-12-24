# Поднять primary LLM-прокси

Цель: основной сервер `<primary>` с cli-proxy-api, доступный только с IP фронта.

Предусловия: решение designer на подъём primary; поручение PM; ключ `SERVERSPACE_TOKEN`; админ-IP для nftables; primary физически отсутствует. Существующий primary не пересоздаётся.

Входные данные: имя сервера, локация `<локация primary>`, образ, cpu/ram/диск/канал, id SSH-ключа, админ-IP, значения токенов (на шаге токенов).

### Шаг 1. Подтвердить отсутствие primary

- Предусловие: ключ доступа есть.
- Команда: `python3 infra-serverspace/scripts/ss.py --version ru servers`
- Ожидается: сервера `<primary>` в списке нет.
- Проверка: имя отсутствует в выводе.
- Если не так: primary существует — остановиться: пересоздание запрещено, любые изменения только на живом сервере.
- Повторный запуск: безопасен.

### Шаг 2. Подготовить SSH-ключ

- Предусловие: есть публичный ключ проекта.
- Команда: `python3 infra-serverspace/scripts/ss.py --version ru ssh-key-add --name <ключ проекта> --public-key-file <путь>`
- Ожидается: `id=<id ключа>`.
- Проверка: `ssh-keys` содержит имя ключа.
- Если не так: ошибка API — `infra-serverspace/references/api.md`.
- Повторный запуск: существующий ключ не дублируется.

### Шаг 3. Посчитать цену

- Предусловие: параметры соответствуют опциям локации `<локация primary>`.
- Команда: `python3 infra-serverspace/scripts/ss.py --version ru price --location kz --image <образ> --cpu <cpu> --ram-mb <ram-mb> --disk-mb <disk-mb> --bandwidth-mbps <bandwidth-mbps>`
- Ожидается: `price=<сумма за месяц>`.
- Проверка: цена не выше бюджета проекта.
- Если не так: дороже бюджета — вопрос PM.
- Повторный запуск: безопасен.

### Шаг 4. Создать сервер

- Предусловие: шаги 1–3 прошли.
- Команда: `python3 infra-serverspace/scripts/ss.py --version ru create --name <primary> --location kz --image <образ> --cpu <cpu> --ram-mb <ram-mb> --disk-mb <disk-mb> --bandwidth-mbps <bandwidth-mbps> --ssh-key-id <id> --prefix <префикс primary> --wait 600`
- Ожидается: `id`, `state=Active`, `ipv4`.
- Проверка: `server --id <id>` показывает `Active`.
- Если не так: код 3 — сервер уже есть (вернуться к шагу 1); ошибка API — `infra-serverspace/references/api.md`.
- Повторный запуск: дубль не создаётся.

### Шаг 5. Bootstrap по SSH

- Предусловие: сервер Active, SSH отвечает.
- Команда: файлы передаются через stdin: `ssh 'cat > /путь/к/файлу' < локальный_файл`. Установить: nftables (22 с админ-IP; правило 8317 закомментировано до появления фронта); пользователь и каталоги `cliproxy` (`/etc/cli-proxy-api` 0700, `/var/lib/cli-proxy-api/auths`); бинарник релиза CLIProxyAPI (linux amd64) с sha256 в `/usr/local/bin/cli-proxy-api`; self-сертификат CN `primary.llm.internal`; unit `cli-proxy-api.service`; `config.yaml` (v8) с плейсхолдерами токенов.
- Ожидается: файлы на месте, `systemctl enable --now cli-proxy-api` без ошибок.
- Проверка: `systemctl is-active cli-proxy-api` — `active`.
- Если не так: `journalctl -u cli-proxy-api -n 50` (вывод чистить от значений).
- Повторный запуск: повторная передача файлов перезаписывает их; сервис перезапускается.

### Шаг 6. Локальная проверка каталога моделей

- Предусловие: сервис активен.
- Команда: `curl -sk https://127.0.0.1:8317/v1/models -H "Authorization: Bearer <CLIENT_KEY>"`
- Ожидается: HTTP 200 и список моделей.
- Проверка: код 200.
- Если не так: 401 — клиентский ключ не в `access.api-keys`; ошибка TLS — сертификат.
- Повторный запуск: безопасен.

### Шаг 7. Зафиксировать IP primary

- Предусловие: шаг 6 прошёл.
- Команда: запись в `knowledge.md` через `office-knowledge`: IP primary с пометкой «неизменяем, пересоздание запрещено», id сервера, дата.
- Ожидается: запись есть.
- Проверка: запись найдена.
- Если не так: блокер учёта.
- Повторный запуск: обновить запись.

Критерий готовности: primary Active, cli-proxy-api отвечает локально, IP зафиксирован. Дальше — `tokens.md`, затем `front-bootstrap.md`.
