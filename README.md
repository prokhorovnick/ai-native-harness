# Харнесс (ai-native-harness)

Агенты и скиллы офиса. Ядро ([ai-native-deploy](https://github.com/prokhorovnick/ai-native-deploy)) ставит на сервер офиса только OpenCode и OpenChamber — харнесс приходит сюда и ставится в проект.

## Состав

```
agents/<роль>.md            — роли (агенты OpenCode)
skills/<домен>/<скилл>/     — скиллы: SKILL.md, references/, scripts/
skills/tree.json            — манифест дерева: домены, роли, бюджеты, маршруты, правила
docs/processes/             — карта бизнес-процессов, контракты, отчёты испытаний
tests/                      — проверки: контракты, сценарии ворот, раннер, генераторы
```

Семь ролей: `pm` (вход заказчика), `designer`, `developer`, `reverse-engineer` (исследование приложений без исходников),
`methodologist`, `meta`, `monitoring`.

## Дерево скиллов

<!-- skills:start -->
- `office-*` — общие правила офиса: процесс, планы, знание, доступы: `office-process`, `office-project`, `office-plans`, `office-knowledge`, `office-secrets`, `office-sdd`, `office-autonomy`.
- `pm-*` — вход заказчика: ведение запроса и итоговый отчёт: `pm-process`, `pm-report`.
- `design-*` — проектирование продукта и его инфраструктуры: `design-research`, `design-ui`, `design-solution-arch`, `design-component-specs`, `design-enterprise`.
- `developer-*` — реализация, поставка и конвейер: `developer-implement`, `developer-git`, `developer-test`, `developer-deploy`, `developer-ci`, `developer-release`.
- `infra-*` — внешние системы и стенды: эксплуатация по решению designer: `infra-cloudcore`, `infra-serverspace`, `infra-domains`, `infra-llm-proxy`, `infra-stand`, `infra-stand-linux`, `infra-stand-windows`, `infra-stand-macos`, `infra-build-android`, `infra-build-ios`.
- `reverse-*` — обратная разработка: исследование приложений без исходников: `reverse-process`, `reverse-registries`, `reverse-lab`, `reverse-acceptance`.
- `methodologist-*` — харнесс: роли, скиллы, проверки и испытания: `methodologist-skill-creator`, `methodologist-harness-guard`, `methodologist-process-tests`.
<!-- skills:end -->

Полное дерево с описаниями — `skills/TREE.md`. Приставка имени — домен; роли, которым скилл доступен, заданы в `skills/tree.json` и проверяются правами `skill`.

## Как попадает в проект

OpenCode читает из каталога проекта:

```
<проект>/.opencode/agents/<роль>.md     — режимы
<проект>/.opencode/skills/**            — скиллы
<проект>/.opencode/commands/*.md        — команды (/office_hire и другие)
```

Харнесс ставится командой `office-hire` (в OpenChamber — `/office_hire`): она клонирует репозиторий по тегу или ветке `main`
и раскладывает `agents/` и `skills/` в `.opencode/` проекта, записывая состав файлов в `.opencode/harness.lock`. Чужие файлы
проекта команда не трогает. Версия харнесса — тег репозитория вида `vГГГГ-ММ-ДД` или `vГГГГ-ММ-ДД-<суффикс>`.

## Правила

- В файле роли — миссия, границы, порядок работы и обязательные скиллы. Процедуры, справочники и шаблоны — в скиллах.
- Модели в ролях не закрепляются: строки `model:` в frontmatter нет — модель назначает заказчик в интерфейсе OpenChamber.
- Права агента — блок `permissions:` в его файле. Правила сопоставляются по шаблону пути, последнее совпадение выигрывает:
  разрешения ставь после общего `deny`, точечные запреты — в конец.
- Инструкции пишет `methodologist`; PM и исполнители заказывают их через Agent Task.
- План работ и to-do — в панели OpenChamber (скилл `office-plans`); знание проекта — в `knowledge.md` (скилл `office-knowledge`).
- Серверы, стенды во внешних системах и эксплуатационные доступы — `developer` (спецификация инфраструктуры — `designer`,
  развёртывание — `developer`); конфиг OpenCode и сервер офиса — `meta`; роли и скиллы — `methodologist`.
- **Состав ролей утверждён заказчиком и фиксирован:** `pm`, `designer`, `developer`, `reverse-engineer`,
  `methodologist`, `meta`, `monitoring`. Агент не создаёт новых агентов и файлы `agents/*.md` вне состава. Права: у methodologist `edit`
  на `agents/` открыт точечно только на семь утверждённых файлов; у остальных `edit` на `agents/**` и `skills/**`
  закрыт; `subagent` разрешён только по именам ролей из состава.
- **Для продукта и его инфраструктуры поиск решения и проектирование — один агент, реализация — другой (не тот же):**
  проектирует `designer`, реализует `developer`. PM не отдаёт эти этапы одному исполнителю и не выполняет их сам.
  Обновление инструкций харнесса PM передаёт напрямую `methodologist`.
- **Заказ ведётся до подтверждённого результата:** переход между этапами не согласуется повторно, препятствие
  становится поручением на устранение, блокер одного шага не останавливает независимые шаги, а заказчик
  привлекается только там, где нужно его решение, доступ или изменение ограничений. Правила, реестр препятствий
  и состояние исполнения — скилл `office-autonomy`; политика проекта — раздел `autonomy` профиля.
- **Приёмка заказа проверяется по критериям:** `accepted` возможен, только когда каждый объявленный критерий
  имеет вердикт `PASS` с доказательством; `FAIL`, `UNVERIFIED`, отсутствующий вердикт и вердикт без
  доказательства оставляют критерий открытым (`sdd.py order remaining`, `order next`, `order can-accept`).

## Проверки

```
python3 skills/methodologist/methodologist-harness-guard/scripts/check_harness.py
python3 skills/methodologist/methodologist-harness-guard/scripts/check_skills.py
python3 skills/methodologist/methodologist-harness-guard/scripts/check_references.py
python3 skills/methodologist/methodologist-harness-guard/scripts/check_version_policy.py
python3 skills/methodologist/methodologist-harness-guard/scripts/check_script_contracts.py
python3 skills/methodologist/methodologist-harness-guard/scripts/check_cli_supply.py
python3 skills/methodologist/methodologist-harness-guard/scripts/check_portability.py --markers tests/portability-markers.txt
python3 -m unittest discover -s tests -p 'test_*.py'
python3 tests/run_scenarios.py --tree current --out /tmp/opencode/runs/w1
python3 tests/run_scenarios.py --tree current --model <модель> --only A01-blocker-becomes-task,A02-stand-offline-no-question --exact --jobs 1 --out /tmp/opencode/runs/autonomy
python3 tests/run_trigger_evals.py --model <модель> --out /tmp/opencode/runs/triggers
python3 tests/trigger_explicit.py --model <модель> --out docs/processes/triggers/explicit-vs-autonomous.json
python3 tests/office_hire_check.py
python3 tests/install_check.py --deploy <репозиторий ядра> --out docs/processes/w7-02-install
python3 tests/role_restrictions_check.py --model <модель> --out docs/processes/w7-02-role-restrictions.json
python3 tests/run_coverage.py --scenarios-report <отчёт сценариев> --out docs/processes/w7-02-coverage.json
python3 tests/compare_baseline.py --baseline docs/migration/baseline/report.json --current <отчёт сценариев> --out docs/processes/w7-05-comparison.md
python3 tests/final_audit.py --repo <репозиторий>
python3 tests/build_docs.py --check
```

`run_coverage.py` выполняет проверки каждого ID реестра `tests/coverage.json`; `final_audit.py` ищет секреты, привязки к прошлым
проектам, ошибки переносимости и сверяет дерево с удалённой веткой; `compare_baseline.py` строит таблицу «было → стало» по
базовому прогону W0.

Сценарии идут в изолированном каталоге с безопасными правами: без записи, shell, сети, форм, секретов и планов в панели.
Триггеры скиллов проверяются наборами `tests/skills/<id>/trigger-set.json`; `trigger_explicit.py` отдельно сравнивает явное
применение скилла и самостоятельный выбор (доля явного применения не является показателем качества выбора).

## Эксплуатация

- Установка и обновление — `office-hire [версия]` в каталоге проекта: версия — тег харнесса или `main`. Повторный запуск
  обновляет управляемые файлы, чужие не трогает; откат — установка прежней версии.
- Версия харнесса — тег `vГГГГ-ММ-ДД` или `vГГГГ-ММ-ДД-<суффикс>`; опубликованный тег не переставляется.
- После правки ролей, скиллов или README: проверки из раздела «Проверки» и `python3 tests/build_docs.py` — дерево
  `skills/TREE.md` и блок скиллов в README генерируются из `skills/tree.json`.
- Доказательства испытаний — `docs/processes/` (описание процессов, отчёты волн, каталоги `w4-08/`, `w6/`, `w7-*`);
  навигация по документам — `docs/processes/README.md`.

## История

Правки харнесса — коммитом в `main`, с тегом для фиксации версии в проекте. Миграция с прежней версии — `docs/migration/README.md`.
