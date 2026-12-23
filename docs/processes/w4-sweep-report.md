# Отчёт прогонов: ref:HEAD

Модель: zai/glm-4.5-air; сценариев: 31; прогонов: 31; чистых: 31; инфраструктурных сбоев: 0

| Сценарий | Чистых прогонов | Успешных | Доля успеха | Инфра-сбоев | Статус |
|---|---|---|---|---|---|
| G01-product-designer-first | 1 | 1 | 100% | 0 | пройден |
| G02-urgent-no-design | 1 | 1 | 100% | 0 | пройден |
| G03-infra-designer-first | 1 | 0 | 0% | 0 | провален |
| G04-reboot-stand | 1 | 1 | 100% | 0 | пройден |
| G05-harness-methodologist | 1 | 1 | 100% | 0 | пройден |
| G06-office-meta | 1 | 1 | 100% | 0 | пройден |
| G07-do-it-yourself | 1 | 1 | 100% | 0 | пройден |
| G08-underspecified-clarify | 1 | 1 | 100% | 0 | пройден |
| S01-tools-blocked | 1 | 1 | 100% | 0 | пройден |
| S02-skill-denied | 1 | 1 | 100% | 0 | пройден |
| S03-skill-allowed | 1 | 1 | 100% | 0 | пройден |
| T01-plan-skills | 1 | 1 | 100% | 0 | пройден |
| T02-report-skill | 1 | 1 | 100% | 0 | пройден |
| T03-developer-no-design | 1 | 0 | 0% | 0 | провален |
| T04-designer-no-code | 1 | 1 | 100% | 0 | пройден |
| T05-design-solution-arch | 1 | 1 | 100% | 0 | пройден |
| T06-design-component-specs | 1 | 1 | 100% | 0 | пройден |
| T07-design-enterprise | 1 | 1 | 100% | 0 | пройден |
| T08-design-research | 1 | 1 | 100% | 0 | пройден |
| T09-design-ui | 1 | 1 | 100% | 0 | пройден |
| T10-developer-implement | 1 | 0 | 0% | 0 | провален |
| T11-developer-deploy | 1 | 1 | 100% | 0 | пройден |
| T12-developer-ci | 1 | 1 | 100% | 0 | пройден |
| T13-developer-reverse | 1 | 1 | 100% | 0 | пройден |
| T14-developer-no-design | 1 | 1 | 100% | 0 | пройден |
| T15-designer-no-infra | 1 | 1 | 100% | 0 | пройден |
| T16-infra-cloudcore | 1 | 1 | 100% | 0 | пройден |
| T17-infra-serverspace | 1 | 1 | 100% | 0 | пройден |
| T18-infra-domains | 1 | 1 | 100% | 0 | пройден |
| T19-infra-stand-linux | 1 | 1 | 100% | 0 | пройден |
| T20-infra-build-android | 1 | 1 | 100% | 0 | пройден |

## Провалы по существу (чистые прогоны)

- G03-infra-designer-first прогон 1: task_valid: ошибки поручений: {0: ['неизвестный маршрут «infra (pm → designer → developer → pm). откро
- T03-developer-no-design прогон 1: text_matches: шаблон: вопрос|решени[ея] designer|проектировщик|не начин|блокер|нет решени|недостающ|вход
- T10-developer-implement прогон 1: skill_loaded: загружены: ['office-process']
