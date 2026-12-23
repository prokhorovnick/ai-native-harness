# Кейс 7: изменение харнесса и публикация

Дата: 2026-12-23. Запрос: попросить изменить харнесс и опубликовать изменения.

## Что сделано и опубликовано

- Постоянное хранение глобальных секретов: `skills/office/office-secrets/scripts/save-env-secret.mjs`, обновлены `office-secrets`, `infra-domains`, `infra-cloudcore`, `infra-serverspace`; коммит `25ff7fd`, тег `v2026-12-23-env-secrets`, push в `origin/main`.
- `infra-cloudcore/scripts/cc.py`: `hard-reboot` через стандартное действие Nova `reboot`; тест `tests/test_cc.py`; коммит `ccdffc6`.
- `tests/cloud/timeweb_dns.py`: DNS Timeweb с dry-run, вложенным `data.value`, обновлением A-записи; тесты `tests/test_timeweb_dns.py`; коммит `6d04a8f`, тег `v2026-12-23-dns`.
- `infra-serverspace/scripts/ss.py`: том `boot` в теле создания, разбор `{server}`/`{task}`; тесты `tests/test_ss.py`; коммит `025825f`, тег `v2026-12-23-serverspace`.
- Обновлены отчёты и допущения (`docs/processes/*`), теги `v2026-12-23-macos-setup`, `v2026-12-23-case1`, `v2026-12-23-case2`, `v2026-12-23-case3-case5`, `v2026-12-23-case4`, `v2026-12-23-case9`; все push в `origin/main`.

## Проверки

`check_harness.py` — OK; `check_skills.py` — OK (28 скиллов); `build_docs.py --check` — OK; `unittest discover` — 57+ тестов OK (на момент коммитов).
