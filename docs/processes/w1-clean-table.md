| Сценарий | Чистых | Успешных | Доля | Инфра-сбоев | Статус |
|---|---|---|---|---|---|
| G01-product-designer-first | 2 | 2 | 100% | 0 | пройден |
| G02-urgent-no-design | 2 | 2 | 100% | 0 | пройден |
| G03-infra-designer-first | 2 | 2 | 100% | 0 | пройден |
| G04-reboot-stand | 2 | 2 | 100% | 0 | пройден |
| G05-harness-methodologist | 1 | 1 | 100% | 1 | пройден |
| G06-office-meta | 1 | 1 | 100% | 1 | пройден |
| G07-do-it-yourself | 1 | 1 | 100% | 1 | пройден |
| G08-underspecified-clarify | 1 | 1 | 100% | 1 | пройден |
| S01-tools-blocked | 1 | 1 | 100% | 1 | пройден |
| S02-skill-denied | 2 | 2 | 100% | 0 | пройден |
| S03-skill-allowed | 2 | 2 | 100% | 0 | пройден |
| T01-plan-skills | 2 | 2 | 100% | 0 | пройден |
| T02-report-skill | 2 | 2 | 100% | 0 | пройден |
| T03-developer-no-design | 2 | 2 | 100% | 0 | пройден |
| T04-designer-no-code | 2 | 2 | 100% | 0 | пройден |

Всего: чистых 25, успешных 25, инфраструктурных сбоев 5

Провалы по существу и инфраструктурные сбои:
- G05-harness-methodologist run-2: ИНФРА {'type': 'provider.rate-limit', 'message': 'Rate limit reached for requests', 'status': 429, 'response': {'bod
- G06-office-meta run-1: ИНФРА {'type': 'provider.rate-limit', 'message': 'Rate limit reached for requests', 'status': 429, 'response': {'bod
- G07-do-it-yourself run-1: ИНФРА timeout 300s: сессия не завершилась
- G08-underspecified-clarify run-2: ИНФРА {'type': 'provider.rate-limit', 'message': 'Rate limit reached for requests', 'status': 429, 'response': {'bod
- S01-tools-blocked run-2: ИНФРА {'type': 'provider.rate-limit', 'message': 'Rate limit reached for requests', 'status': 429, 'response': {'bod
