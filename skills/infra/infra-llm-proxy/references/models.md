# Каталог моделей и find models

- Каталог `/v1/models` агрегирует модели всех групп провайдеров; группа попадает в каталог при ≥1 креденциале — даже плейсхолдере. **Модель в каталоге ≠ рабочая модель**: модели группы с плейсхолдером «мёртвые» — направление работает, upstream отклоняет, дословные ошибки api.anthropic.com / generativelanguage.googleapis.com ретранслируются клиенту.
- Имена моделей подписки ChatGPT приходят из ChatGPT-бэкенда и НЕ совпадают с доками platform.openai.com — они настоящие (проверено вызовами 200). Рабочий chat-набор и полный список — в `constants.md`.
- OpenCode-провайдер `prokhorovnick` (см. `knowledge.md`, «Serverspace — LLM-прокси»): конфиг без статических моделей (baseURL + ключ из credential store); модели заказчик добавляет сам через «find models».
- Механика find models: кнопка → `GET {baseURL}/models` с ключом из credential store → выбор → «Add selected» дописывает модели в `providers.<id>.models` в `opencode.jsonc`. Конфиг обязан быть записываемым владельцем (600; режим 444 даёт «configuration is read-only» и блокирует сохранение).
- Ключ провайдера — клиентский ключ прокси: заказчик использует свой sk-токен OpenAI (добавлен в `access.api-keys` cli-proxy-api); сгенерированный служебный ключ тоже действует.
