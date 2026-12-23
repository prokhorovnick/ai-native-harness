# Вычеркнутые факты

Сюда попадают факты прежних инструкций, которые сознательно не перенесены. Каждый факт указан дословно, чтобы сверка `tests/facts_inventory.py` считала его вычеркнутым, а не потерянным. Причина обязательна.

## office-process (прежний manage-workflows)

- `references/pdlc.puml` — PlantUML-диаграмма больше не источник правды: процесс описан таблицами и правилами переходов.
- `references/tweak_methodology.puml` — то же.
- `references/tweak_server.puml` — то же.
- `references/other.puml` — то же.
- `plantuml -tsvg references/<процесс>.puml` — рендер диаграмм как обязательный шаг процесса не используется.
- `check_harness.py` — проверка состава и прав описана в `methodologist-harness-guard`.

## office-secrets (прежний manage-openchamber)

- `parameters.html` — раздел «Файловые инструменты» относится к возможностям среды, а не к доступам.
- `skills/manage-openchamber/scripts/office-key.mjs` — путь заменён на `skills/office/office-secrets/scripts/office-key.mjs`.

## office-plans (прежний manage-plans)

- `/plans/1797954381044-plan.md` — пример пути плана из тест-кейса; путь зависит от проекта и времени.
- `/tmp/opencode/plan-tick-check.txt` — временный файл проверки из тест-кейса.

## office-knowledge (прежний manage-knowledge)

- `openrc.sh` — профиль OpenStack перенесён в `infra-cloudcore`.
