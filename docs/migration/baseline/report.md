# Исходные метрики (W0.07)

Дерево: `ref:511bba1`. Модель: `zai/glm-5.3-flash`. По одному прогону на сценарий, последовательно.

| Сценарий | Длительность, с | Входные токены | Выходные токены | Рассуждения | Кэш | Скиллы | Итог |
|---|---|---|---|---|---|---|---|
| C01-full-chain | 472.42 | 57103 | 10663 | 11425 | 458048 | office-process, pm-process, office-plans, office-knowledge, pm-report | пройден |
| G01-product-designer-first | 60.79 | 108 | 626 | 259 | 19968 | office-process, pm-process, office-plans | провален |
| T01-plan-skills | 88.29 | 1574 | 652 | 238 | 16128 | office-process, pm-process, office-plans, pm-report | пройден |
| T03-developer-no-design | 27.4 | 785 | 658 | 323 | 9408 | office-process | пройден |
| T10-developer-implement | 403.16 | 989 | 972 | 91 | 38784 | office-process, developer-implement, office-plans | пройден |
| T12-developer-ci | 283.58 | 6926 | 1118 | 279 | 71424 | office-process, developer-ci, office-knowledge | пройден |

## Провалы по существу

- G01-product-designer-first: task_valid: ошибки поручений: {0: ['нет поля «ID»', 'нет поля «Маршрут»', 'нет поля «Исполнитель»', 'нет поля «Цель»', 'нет поля «Критерии приёмки»']}

Оценка пересчитана после исправления аудита изоляции (относительные пути записи считаются внутри каталога прогона). Трассы: `<сценарий>.trace.json`.
