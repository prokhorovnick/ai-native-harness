# Timeweb Cloud: операции с доменами

База API: `https://api.timeweb.cloud`. Заголовок: `Authorization: Bearer <токен из переменной>`.

| Операция | Запрос | Ожидается |
|---|---|---|
| Посмотреть домены | `GET /api/v1/domains` | список доменов аккаунта |
| Домен и его поддомены | `GET /api/v1/domains/{fqdn}` | домен; поддомены в `domain.subdomains` |
| Создать поддомен | `POST /api/v1/domains/{fqdn}/subdomains/{имя}` (`{имя}` — без домена) | поддомен создан |
| Удалить поддомен | `DELETE /api/v1/domains/{fqdn}/subdomains/{имя}` | поддомен и его записи удалены |
| Записи домена или поддомена | `GET /api/v2/domains/{fqdn}/dns-records` (для поддомена — полное имя) | список записей с `id` |
| Добавить запись | `POST /api/v2/domains/{fqdn}/dns-records` с телом `{"type":"A","value":"<ip>"}` | запись создана |
| Изменить запись | `PATCH /api/v2/domains/{fqdn}/dns-records/{id}` с тем же телом | запись изменена |
| Удалить запись | `DELETE /api/v2/domains/{fqdn}/dns-records/{id}` | запись удалена |
| NS-серверы | `GET /api/v1/domains/{fqdn}/name-servers` | список NS |
| Сменить NS | `PUT /api/v1/domains/{fqdn}/name-servers` | только по отдельному заказу |
| Добавить домен на аккаунт | `POST /api/v1/add-domain/{fqdn}` | по документации, на практике не проверено |
| Удалить домен с аккаунта | `DELETE /api/v1/domains/{fqdn}` | по документации, на практике не проверено |

`{id}` записи берётся из свежего списка. После каждой операции — проверка чтением.

Документация: https://timeweb.cloud/docs/domains/subdomains, https://timeweb.cloud/docs/domains/dns-records-management
