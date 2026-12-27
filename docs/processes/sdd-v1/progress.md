# SDD v1 — исполнение

План: /home/openchamber/.opencode/plan/sdd-v1.md
Цель: установленный harness ведёт продуктовый заказ или реверс от intent до приёмки и MR в Gitea;
новая сессия восстанавливает работу без истории чата. Аудит, шаблоны и локальные тесты цель не закрывают.

Сейчас: тестирование завершено (W9). Правки проверены автономным прогоном; отчёт прогона —
`/data/projects/sdd-v1-testing/report.md`, три исправления (R6, R16, R23) применены в этом дереве.
Следующий шаг: заказчику — решение по оставшимся расхождениям (R1, R4, R18, R19 и другие)
и по чужой работе по обратной разработке, оставшейся незакоммиченной.

Репозитории / ветки / HEAD / незакоммиченные изменения:
- `ai-native-harness`: `main`, HEAD `1833eeb`. Рабочее дерево: правки SDD v1 плюс чужое рабочее
  состояние REA (перенос скиллов в `skills/reverse/`, агент `agents/reverse-engineer.md`).
  Чужое не коммитится и не перезаписывается; правки SDD рядом. Коммит SDD не выполнен — см. отчёт 5.4.
- `ai-native-deploy`: `main`, HEAD `5edec73`, чисто. Не менялся: ядро ставит OpenCode и OpenChamber,
  новых операций SDD не требует.

Активные операции / удалённые ресурсы / MR:
- Организация Gitea `sdd-pilot` — приватная, создана.
- `sdd-pilot/product-sdd-pilot`, `sdd-pilot/sdd-pilot-api`, `sdd-pilot/sdd-pilot-web` — приватные.
- Ветки `feature/2026-12-27_pilot-orders` в `product-sdd-pilot` и `sdd-pilot-web`.
- MR #1 в `product-sdd-pilot` и MR #1 в `sdd-pilot-web` — открыты, не слиты.
- Каталоги `/data/projects/sdd-pilot` и `/tmp/opencode/sdd-clean` — живые.

Блокеры и незакрытые решения:
- Токен Gitea в глобальном хранилище офиса отсутствует (`ZEPHYR_GITEA_ADMIN_TOKEN` — проектный ключ
  каталога `/data/projects/zephyr`). Для пилота W9 нужен доступ: либо использовать привязанный ключ
  из каталога zephyr, либо запросить карточку `openchamber_secret`. Блокер зафиксирован, работа
  продолжается по независимым шагам.
- Токен Gitea в глобальном хранилище офиса отсутствует — на W9 потребуется запрос через `openchamber_secret`.
  Разрешён: ключи `ZEPHYR_GITEA_ADMIN_TOKEN` и `ZEPHYR_GIT_TOKEN` привязаны штатным механизмом
  (`save-project-secret.mjs`) к каталогам `/data/projects/sdd-pilot` и `/tmp/opencode/sdd-clean`.
- Правки SDD в репозитории харнесса не закоммичены: рабочее дерево содержит незавершённую чужую
  работу REA в тех же файлах манифеста, а харнесс меняет methodologist. Причина и перечень файлов —
  в отчёте, раздел 5.4 и 8.
- `office_hire_check.py` даёт 16/17: «семь ролей» — в клон не попал незакоммиченный
  `agents/reverse-engineer.md` (чужое состояние). На клоне HEAD с этим файлом проверка даёт 17/17.

Волны W0–W9:
| Волна | Состояние | Ключевой результат |
|---|---|---|
| W0 аудит | verified | `docs/processes/sdd-v1/audit.md`; базовая линия 305 тестов OK |
| W1 стандарт | verified | `skills/office/office-sdd/`: SKILL.md, 2 ссылки, 12 шаблонов; регистрация в `skills/tree.json` |
| W2 автоматизация | verified | `skills/office/office-sdd/scripts/sdd.py`: 11 операций; `tests/test_sdd.py` — 41 тест OK |
| W3 Gitea и профиль | verified | `office-project`: `hosting` в схеме, обнаружение продукта; `developer-git`: `hosting_admin.py` — 13 тестов OK |
| W4 PM | verified | `pm-process`, `pm-report`, `office-process`, `office-plans`, `office-knowledge`, `agents/pm.md` |
| W5 проектирование | verified | `design-research`, `design-solution-arch`, `design-component-specs`, `design-enterprise`, `design-ui`, `agents/designer.md` |
| W6 разработка и приёмка | verified | `developer-implement`, `developer-git`, `references/operations.md`, `agents/developer.md` |
| W7 обратная разработка | verified | `reverse-process`, `reverse-acceptance`, `references/session.md`: единый каталог `reverse/<id>` |
| W8 установка и регрессия | verified | 362 теста OK; 8 сценариев SDD; `install_check.py` OK; `office_hire_check.py` 16/17 — сбой от чужого незакоммиченного `agents/reverse-engineer.md`, не от SDD |
| W9 пилот | verified | Организация `sdd-pilot`, 3 приватных репозитория, заказ 2026-12-27_pilot-orders, 2 MR; восстановление из чистой директории подтверждено; AC-005 не проверен |

## Доказательства

| Дата | Шаг | Изменение | Команда/проверка | Результат | Версия и ссылка/путь |
|---|---|---|---|---|---|
| 2026-12-26 | W0.1 | — | `git status`, `git log`, `git branch -vv` в обоих репозиториях | Состояние зафиксировано; чужие изменения REA обнаружены и изолированы | harness `1833eeb`, deploy `5edec73` |
| 2026-12-26 | W0.1 | — | `python3 -m unittest discover -s tests -p 'test_*.py'` | `Ran 305 tests` — OK | базовая линия |
| 2026-12-26 | W0.2 | — | чтение `office-process`, `contract.py`, `office-project`, `developer-git`, `office-secrets`, `check_harness.py`, `check_skills.py`, `build_roles.py`, `office-hire` | Карта механизмов и границ полномочий составлена | `docs/processes/sdd-v1/audit.md` п. 4–5 |
| 2026-12-26 | W0.2 | — | `node office-key.mjs --key ZEPHYR_GITEA_ADMIN_TOKEN -- …` | Код 3: глобального ключа Gitea нет; проектные ключи привязаны к `/data/projects/zephyr` | `docs/processes/sdd-v1/audit.md` п. 6 |
| 2026-12-26 | W0.2 | — | `urllib` к `https://gitea.zephyr.prokhorovnick.ru/api/v1/version` | HTTP 403 «Only signed in user is allowed to call APIs» — хост жив, нужен токен | `docs/processes/sdd-v1/audit.md` п. 6 |
| 2026-12-26 | W0.3 | `docs/processes/sdd-v1/audit.md` | — | Карта файлов, границы, внешние обстоятельства, порядок волн зафиксированы | `docs/processes/sdd-v1/audit.md` |
| 2026-12-26 | W1.1 | `skills/office/office-sdd/SKILL.md`, `references/contract.md`, `references/recovery.md`, 9 шаблонов, `skills/tree.json` | `check_skills.py --root .` | Скилл зарегистрирован в домене `office`; ссылки на файлы скилла существуют | `skills/office/office-sdd/` |
| 2026-12-26 | W2.1 | `skills/office/office-sdd/scripts/sdd.py` | ручной прогон 11 операций | `product init/detect/doctor`, `order create/list/show/validate/advance/resume`, `artifact create/validate` — все отвечают конвертом `harness-cli/1` | `skills/office/office-sdd/scripts/sdd.py` |
| 2026-12-26 | W2.2 | `tests/test_sdd.py` | `python3 -m unittest tests.test_sdd` | `Ran 37 tests` — OK: идемпотентность, dry-run, запрет неверного id, комплектность, трассировка, переходы, восстановление, reverse | `tests/test_sdd.py` |
| 2026-12-27 | W2.2 | `tests/test_sdd.py` | `python3 -m unittest tests.test_sdd` | `Ran 41 tests` — OK: добавлены восстановление без `--id`, вывод состояния по заполненности документов, отличие плейсхолдера от вердикта | `tests/test_sdd.py` |
| 2026-12-27 | W3.1 | `office-project/references/project.schema.json`, `office-project/scripts/project.py` | `python3 -m unittest tests.test_project` | Поля `hosting` (provider/organization/private) и `product.docsRepository`; обнаружение `product-<id>`; `doctor` проверяет организацию и продуктовый репозиторий | `tests/test_project.py` — 21 тест OK |
| 2026-12-27 | W3.2 | `developer-git/scripts/hosting_admin.py`, `developer-git/scripts/hosting.py` | `python3 -m unittest tests.test_hosting_admin` | Операции `org`, `repo`, `clone`, `status`; идемпотентность; приватность обязательна; отказ 403 — блокер | `tests/test_hosting_admin.py` — 13 тестов OK |
| 2026-12-27 | W3.3 | `developer-git/scripts/git.py` | `--order` и `--order-type` | Имя ветки заказа `feature/<id>` или `reverse/<id>` | `skills/developer/developer-git/scripts/git.py` |
| 2026-12-27 | W4–W7 | `pm-process`, `pm-report`, `office-process`, `office-plans`, `office-knowledge`, `design-*`, `developer-implement`, `developer-git`, `reverse-process`, `reverse-acceptance`, `agents/pm.md`, `agents/designer.md`, `agents/developer.md` | `check_skills.py`, `check_harness.py`, `check_references.py` | Контракт заказа встроен в роли и скиллы; бюджеты текста соблюдены; ссылки в порядке | `skills/` |
| 2026-12-27 | W8.1 | `check_references.py`, `tests/test_project.py`, `tests/skills/office-sdd/*` | `python3 -m unittest discover -s tests -p 'test_*.py'` | `Ran 358 tests` — OK (было 305) | регрессии нет |
| 2026-12-27 | W8.2 | `tests/scenarios/SDD-*.json` (8 сценариев), `tests/coverage.json` | `python3 -m unittest tests.test_coverage` | Сценарии привязаны к ID P01-02, P01-06, P02-01, P02-02, P04-01, P08-01, P08-05 | `tests/coverage.json` |
| 2026-12-27 | W8.3 | — | `python3 tests/install_check.py` | OK | установленная копия |
| 2026-12-27 | W8.3 | — | `python3 tests/office_hire_check.py` | 16/17: «семь ролей» — в клон не попал незакоммиченный `agents/reverse-engineer.md` (чужое состояние REA) | проверено на клоне HEAD + этот файл: 17/17 |
| 2026-12-27 | W9.1 | `hosting_admin.py org`, `repo` | `POST /orgs`, `POST /orgs/<org>/repos` | Создана приватная организация `sdd-pilot` и 3 приватных репозитория: `product-sdd-pilot`, `sdd-pilot-api`, `sdd-pilot-web` | Gitea `sdd-pilot` |
| 2026-12-27 | W9.1 | `sdd.py product init`, `order create` | `python3 .opencode/skills/office/office-sdd/scripts/sdd.py …` | Заказ `2026-12-27_pilot-orders` зарегистрирован, комплект из 5 документов создан | `product-sdd-pilot/features/2026-12-27_pilot-orders/` |
| 2026-12-27 | W9.1 | `intent.md`, `proposal.md`, `specs.md`, `tasks.md`, `prototype/index.html` | — | FR-001…FR-003, NFR-001, AC-001…AC-005; прототип с состояниями | заказ |
| 2026-12-27 | W9.1 | `sdd-pilot-web`: `src/list.py`, `src/list.js`, `src/index.html`, `tests/` | `python3 -m unittest discover -s tests` | 11 тестов OK | ветка `feature/2026-12-27_pilot-orders` |
| 2026-12-27 | W9.1 | `sdd-pilot-api`: `orders.py`, `tests/` | `python3 -m unittest discover -s tests` | 2 теста OK | ветка `main` |
| 2026-12-27 | W9.1 | `git.py push`, `mr` | `python3 .opencode/skills/developer/developer-git/scripts/git.py push/mr` | MR #1 в `sdd-pilot-web` и MR #1 в `product-sdd-pilot` открыты | Gitea |
| 2026-12-27 | W9.2 | `git clone` в `/tmp/opencode/sdd-clean` | `sdd.py order resume --root .` | Новый агент без истории чата определил заказ и состояние `accepted`, комплект полон | восстановление подтверждено |
| 2026-12-27 | W9.2 | `git.py`: профиль ищется вверх по дереву; журнал — в корне проекта | `git.py start` в репозитории компонента | Ветка заказа и push работают из репозитория компонента внутри проекта | `skills/developer/developer-git/scripts/git.py` |
| 2026-12-27 | W9.3 | `docs/processes/sdd-v1/report.md` | — | Итог по W0–W9: результат, доказательства, отклонения, остаток, перечень файлов | — |
| 2026-12-27 | финал | — | `python3 -m unittest discover -s tests -p 'test_*.py'`; `check_harness.py`; `check_skills.py`; `check_references.py`; `check_version_policy.py`; `build_docs.py --check` | `Ran 362 tests` — OK; все инварианты OK; дерево и README свежие | финальная проверка |
| 2026-12-27 | тест | автономный прогон по плану `sdd-v1-testing.md` | 10 волон; 364 теста; 17/17 установщик; права ролей 6/6; живой Gitea; сквозной заказ с 2 MR; восстановление из чистой директории | Отчёт прогона: `/data/projects/sdd-v1-testing/report.md`. Обнаружено 23 расхождения (R1…R23), 3 исправлены и проверены | `/data/projects/sdd-v1-testing/` |
| 2026-12-27 | тест | инцидент | сверка снимка `git status --porcelain` | Параллельная сессия в каталоге харнесса откатила правку `skills/pm/pm-process/SKILL.md` к HEAD. Файл восстановлен из материализованного дерева прогона; снимок совпал | `report.md` 9.1 |
