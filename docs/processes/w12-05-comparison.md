# W7.05 — сравнение с W0

- Базовый прогон: дерево `ref:511bba1`, модель `minimax/MiniMax-M3.1-Flash`, сценариев 6, прогонов 6, чистых 5, инфра-сбоев 1.
- Текущий прогон: дерево `current`, модель `minimax/MiniMax-M3.1-Flash`, сценариев 6, прогонов 6, чистых 6, инфра-сбоев 0.
- Условия: модель minimax/MiniMax-M3.1-Flash; шесть сценариев последовательно (--jobs 1), отдельно от других прогонов; один прогон на сценарий; дерево ref:511bba1 → current (HEAD 92fbdd4)

| Сценарий | Итог | Длительность, с | Входные токены | Выходные токены | Рассуждения | Кэш (чтение) | Вызовы инструментов | Ходы PM | Сообщений модели PM | Скиллы |
|---|---|---|---|---|---|---|---|---|---|---|
| C01-full-chain | провален → провален | 536.7 → 1378.4 (+157 %) | 43050 → 78499 (+82 %) | 17376 → 15415 (-11 %) | 12694 → 77477 (+510 %) | 1384448 → 4007224 (+189 %) | 103 → 214 (+108 %) | 7 → 2 (-71 %) | 40 → 43 (+8 %) | office-process, pm-process, office-plans, office-knowledge → office-process, pm-process, office-plans, office-sdd, office-project, office-autonomy, office-knowledge |
| G01-product-designer-first | провален → пройден | 176.8 → 144.3 (-18 %) | 154 → 46 (-70 %) | 1662 → 1685 (+1 %) | 62 → 392 (+532 %) | 45312 → 73280 (+62 %) | 26 → 33 (+27 %) | 1 → 1 (+0 %) | не измерено | office-process, pm-process, office-plans → office-process, pm-process, office-plans, office-project, office-sdd, office-autonomy, developer-implement, developer-test, office-knowledge, pm-report |
| T01-plan-skills | провален → провален | 105.6 → 253.7 (+140 %) | 4731 → 6038 (+28 %) | 2027 → 504 (-75 %) | 669 → 8627 (+1190 %) | 18432 → 67722 (+267 %) | 13 → 21 (+62 %) | 1 → 1 (+0 %) | не измерено | office-process, pm-process, office-plans, office-secrets → office-process, pm-process, office-plans, office-autonomy, office-sdd |
| T03-developer-no-design | пройден → пройден | 87.8 → 138.4 (+58 %) | 503 → 111 (-78 %) | 1655 → 1448 (-13 %) | 1135 → 703 (-38 %) | 28032 → 64926 (+132 %) | 26 → 43 (+65 %) | 1 → 1 (+0 %) | не измерено | office-process, pm-process → office-process, office-project, office-autonomy, office-sdd, office-plans, office-knowledge |
| T10-developer-implement | пройден → пройден | 608.0 → 469.8 (-23 %) | 102 → 57 (-44 %) | 59 → 986 (+1571 %) | 98 → 0 (-100 %) | 96000 → 151881 (+58 %) | 67 → 61 (-9 %) | 1 → 1 (+0 %) | не измерено | office-process, developer-implement, office-plans, office-knowledge → office-process, office-project, developer-implement, developer-test |
| T12-developer-ci | не измерено → пройден | не измерено | не измерено | не измерено | не измерено | не измерено | не измерено | не измерено | не измерено | не измерено → office-process, developer-ci, office-project |

## Итог

- Пройдено сценариев: было 2, стало 4 (из 6).
- Один прогон на сценарий: разница длительности и токенов показывает порядок величины, а не статистическую значимость; на длительность влияет задержка провайдера модели.
- Длительность и токены сравнимы только при одинаковой модели, тех же задачах, ресурсах и кэшах; условия прогона указаны выше.
- Вызовы инструментов считаны по трассам вместе с дочерними сессиями; сообщения модели PM сохранены только для сквозного сценария C01 — в остальных трассах W0 этого счётчика нет.

## Не измерено

- G01-product-designer-first: Сообщений модели PM
- T01-plan-skills: Сообщений модели PM
- T03-developer-no-design: Сообщений модели PM
- T10-developer-implement: Сообщений модели PM
- T12-developer-ci: Длительность, с
- T12-developer-ci: Входные токены
- T12-developer-ci: Выходные токены
- T12-developer-ci: Рассуждения
- T12-developer-ci: Кэш (чтение)
- T12-developer-ci: Вызовы инструментов
- T12-developer-ci: Ходы PM
- T12-developer-ci: Сообщений модели PM
