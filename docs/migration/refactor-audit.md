# Реестр проблем рефакторинга харнесса

Дата аудита: 2026-12-24. Исходный коммит: `511bba1`. Область: `agents/`, `skills/`, `tests/`, `README.md`, `docs/`.
Значения пилотных проектов (имена, адреса, домены, идентификаторы) в реестре не приводятся: перечислены только файлы и вид зависимости.
Автоматический поиск: `/tmp/opencode/w0/audit-scan.json` — 146 файлов с кандидатами, из них в поставке `agents/` и `skills/` — 70.

Каждая строка связывает проблему, файлы, требование к результату, проверку и волну плана.

## A. Проектные зависимости в поставке

| ID | Проблема | Файлы | Требование | Проверка | Волна |
|---|---|---|---|---|---|
| A-01 | Имена пилотных стендов и продуктов в инструкциях | `skills/developer/developer-ci/references/{dispatcher,platform-tests,runners}.md`; `skills/infra/infra-stand/references/runner.md`; `skills/infra/infra-stand-{linux,macos,windows}/references/{build-env,deploy,management,operate,rdp,known-issues,from-scratch}.md`; `skills/infra/infra-build-{android,ios}/**` | Имена только из профиля проекта; в инструкции — шаблон `<product>-vm-<ОС>` | `check_portability.py`, U01, N01 | W1 |
| A-02 | Реальные адреса и идентификаторы ресурсов | `skills/infra/infra-llm-proxy/references/{constants,diagnostics,models}.md`, `runbooks/*.md`; `skills/infra/infra-stand-linux/references/{deploy,management}.md`, `scripts/README.md`; `skills/infra/infra-stand-windows/references/{deploy,rdp}.md`; `skills/infra/infra-build-android/references/build-env.md` | Адреса, ID, домены и учётные записи — только в профиле и знании проекта | `check_portability.py`, P03-06 | W1 |
| A-03 | Домены и учётные записи заказчика в скилле LLM-прокси | весь `skills/infra/infra-llm-proxy/` | Скилл описывает метод «primary + одноразовый фронт»; состав, домены, модели и ключи — входные данные | P03-01, U01, ревью W1.03 | W1 |
| A-04 | Проверка конкретного клиента и адреса его сервиса | `skills/infra/infra-build-android/SKILL.md`, `references/build-env.md` | Проверка — по сценарию проекта; примеры — синтетические | E09, N07 | W1 |
| A-05 | Опасные значения по умолчанию в исполняемых скриптах | `infra-stand-linux/scripts/{create_server.py,ensure_access.py,deploy_guest.sh}`; `infra-stand-windows/scripts/{create_server.py,gen_answer.py,ensure_access.py}`; `infra-stand-{linux,macos,windows}/scripts/bridge/server.mjs`; `infra-stand-windows/scripts/oem/provision.ps1` | Обязательные параметры без значений по умолчанию; отказ до изменения при отсутствии цели | unit-тесты скриптов, P03-06, U01 | W1 |
| A-06 | Отправка отчёта установки на фиксированные адреса | `infra-stand-macos/scripts/pkg/postinstall` | Сетевая доставка отчёта только по явному параметру; по умолчанию — локальный файл | unit-тест postinstall, проверка отсутствия исходящих адресов | W1 |
| A-07 | Идентификаторы виртуальной машины и серийные номера в файлах сборщика | `infra-stand-macos/scripts/builder/{build_meta.json,boottree/EFI/OC/config.plist,patch_*.py,build_efi.py}`; `references/a8-postinstall-report.txt` | Сгенерированные идентификаторы не поставляются; при необходимости создаются на сборщике | `check_portability.py` | W1 |
| A-08 | Абсолютные пути конкретной машины и сборщика | `check_harness.py`; `infra-stand-macos/scripts/builder/*.py`, `scripts/README.md`; `infra-stand-{linux,macos}/scripts/bridge/server.mjs`; `agents/{meta,methodologist}.md` | Пути офиса — только там, где это контракт платформы офиса; пути сборщика и проекта — параметры | `check_portability.py`, U05 | W1 |
| A-09 | Пути сборочного окружения пилота в инструкциях и шаблонах | `developer-ci/references/{runners,platform-tests}.md`, `templates/{ci,release}.yml`, `infra-stand-*/references/build-env.md` | Каталоги инструментов и кэшей определяются профилем стенда и проекта | W6.03, N07–N09 | W1, W2 |

## B. Целостность ссылок, путей и структуры

| ID | Проблема | Файлы | Требование | Проверка | Волна |
|---|---|---|---|---|---|
| B-01 | Ссылки на вынесенный `console.md` | `infra-stand-macos/references/{operate,deploy,from-scratch}.md`; `infra-stand-windows/references/operate.md`; `infra-cloudcore/references/api.md`; `infra-stand/references/console.md` | Все ссылки ведут на существующие файлы в репозитории и установленной копии | `check_references.py`, P05-04 | W1 |
| B-02 | Три разные базы путей к скриптам | `office-process/SKILL.md`, `office-secrets/SKILL.md`, ранбуки стендов и LLM-прокси, `infra-cloudcore/references/runbooks/*` | Единое правило разрешения пути относительно установленного скилла | `check_references.py`, U05 | W1 |
| B-03 | Расхождение имён каталогов стенда в двух справочниках | `developer-ci/references/runners.md` против `infra-stand/references/runner.md`, `infra-stand-linux/references/management.md` | Один источник факта о путях; фактические пути — из конфигурации моста | W5.06, N07 | W1 |
| B-04 | Путь регистрации моста не совпадает с путём установки | `infra-stand-linux/references/management.md`, `infra-stand-macos/references/management.md`, `infra-stand-windows/references/deploy.md` | Блок регистрации формируется из фактического каталога установки | P03-10, N04, N07–N09 | W1 |
| B-05 | Ранбуки расходятся с исполняемыми скриптами | `infra-stand-{linux,macos,windows}/references/runbooks/deploy.md`, `infra-cloudcore/references/runbooks/*`, `infra-serverspace/references/runbooks/*` | Каждая команда и флаг соответствуют CLI; порядок шагов исполним | `check_script_contracts.py`, W5.05 | W1, W5 |
| B-06 | Windows: инструкция говорит IDE, скрипт требует SATA, загрузка образа не задаёт свойство | `infra-stand-windows/SKILL.md`, `references/deploy.md`, `scripts/create_server.py` | Единое требование к шине диска во всех местах | unit-тест create_server, N08 | W1 |
| B-07 | Ранбуки стендов вызывают инструменты до их установки и имеют неверные зависимости шагов | `infra-stand-windows/references/runbooks/deploy.md`, `infra-stand-macos/references/runbooks/deploy.md`, `infra-stand-linux/references/runbooks/deploy.md` | Порядок шагов исполним: зависимости идут раньше проверок | W5.05, N07–N09 | W1, W5 |
| B-08 | Статусы `planned` у реализованных скиллов | `skills/tree.json` | Статус соответствует наличию и проверкам скилла | `check_harness.py`, unit-тест манифеста | W1 |
| B-09 | Повреждённые строки и дубли правил | `infra-stand-linux/references/known-issues.md`, `infra-stand-macos/references/known-issues.md`, `infra-build-ios/references/build-env.md`, `agents/methodologist.md` | Текст без обрывов и повторов; правила уникальны | `check_skills.py`, ревью | W1 |
| B-10 | Генератор ролей содержит устаревшее тело и жёсткую матрицу | `tests/build_roles.py`, `docs/processes/role-bodies/*` | Генерация идемпотентна и не теряет правила ролей | unit-тест генератора | W1 |
| B-11 | Документация смешивает этапы и устаревшие статусы | `README.md`, `test-cases.md`, `tests/README.md`, `docs/processes/{README,core-mapping,final-report,release-ci-report,cloud-phase-report,review,scenarios,contracts,processes}.md` | Действующие правила отделены от исторических отчётов; статусы актуальны | ревью W7.05 | W1, W7 |

## C. Версии и устаревающие факты

| ID | Проблема | Файлы | Требование | Проверка | Волна |
|---|---|---|---|---|---|
| C-01 | Версии инструментов и платформ в постоянных инструкциях | `developer-ci/references/*`, `infra-stand-*/references/{build-env,management,operate,deploy}.md`, `infra-build-*/references/build-env.md`, `infra-serverspace/SKILL.md`, `infra-llm-proxy/references/*` | Инструкция задаёт требования совместимости и способ проверки; версии — в проекте, lock-файлах и состоянии среды | `check_version_policy.py`, U03, U04, P04-02 | W2 |
| C-02 | Факты разных пилотов смешаны в одном справочнике | `developer-ci/references/{gitea-actions,runners,dispatcher,platform-tests,version-convention}.md` | Каждый факт имеет источник, версию среды и дату проверки либо помечен как требование | P04-02, W6.09 | W2, W6 |
| C-03 | Статусы «проверено» без указания среды и времени | все references с ✅/📄/📚 | Постоянная инструкция не содержит статусов конкретного прогона; результаты — в отчётах и состоянии | `check_version_policy.py` | W2 |
| C-04 | Жёсткие версии и параметры в шаблонах CI | `developer-ci/templates/{ci,release}.yml` | Шаблоны генерируются по профилю; версии действий — поддерживаемые и проверяемые | W6.02, A04 | W6 |
| C-05 | Противоречия правил (удаление тегов, подтверждение удаления, повторы, исключения) | `developer-release/references/release-cycle.md`, `developer-ci/references/version-convention.md`, `infra-serverspace/references/api.md`, `infra-stand/references/runner.md` | Одно правило — одно место; конфликты разрешены явно | ревью W4, W6 | W4, W6 |

## D. Безопасность и права

| ID | Проблема | Файлы | Требование | Проверка | Волна |
|---|---|---|---|---|---|
| D-01 | Форма запрашивает пароль и профиль открытым текстом | `infra-cloudcore/references/profile.md` | Обычная форма — только несекретные поля; секреты — приватной карточкой | S02-01, статическая проверка | W1 |
| D-02 | Противоречивые требования к чтению хранилища секретов | `office-secrets/SKILL.md`, `references/*`, `check_harness.py`, скиллы `infra-*` | Агент не читает значения; использование — через штатную операцию; правила согласованы | S02-01, `check_harness.py` | W1 |
| D-03 | Права ролей шире необходимых или не согласованы с манифестом | `agents/*.md`, `skills/tree.json`, `check_harness.py` | Минимальные права; каждое разрешение объяснено; запреты не ослабляются ради тестов | `check_harness.py`, P05-02 | W1 |
| D-04 | Проверка прав завязана на абсолютный путь репозитория | `check_harness.py` | Проверка работает в репозитории и в установленной копии | U05, P05-04 | W1 |
| D-05 | Изоляция проектов по имени ресурса | `infra-cloudcore/references/api.md`, `infra-stand/SKILL.md` | Принадлежность ресурса проверяется по проекту, профилю и идентификаторам, а не только по префиксу | P03-02, U02 | W1, W2 |

## E. Процесс и роли

| ID | Проблема | Файлы | Требование | Проверка | Волна |
|---|---|---|---|---|---|
| E-01 | Текстовый и JSON-контракты расходятся | `office-process/scripts/check_{plan,task}.py`, `tests/check_contracts.py`, `office-process/references/templates.md` | Единый контракт; текст формируется из структуры | unit-тесты контракта, P01-02 | W4 |
| E-02 | Чекер не проверяет применимость решения | `check_task.py`, `office-process/SKILL.md` | Применимость — отдельное проверяемое утверждение исполнителя | P02-03, P02-04 | W4 |
| E-03 | Одинаковый маршрут для любого масштаба изменения | `office-process/SKILL.md`, `pm-process/SKILL.md`, `design-*/SKILL.md` | Масштаб задачи и повторное использование решений описаны явно | P02-02, P02-03, P02-06 | W4 |
| E-04 | Жёсткие архитектурные предписания | `design-solution-arch/SKILL.md`, `design-enterprise/SKILL.md` | Архитектура и инфраструктура определяются требованиями и профилем | P02-05, P02-06, E02, E03 | W4 |
| E-05 | Карточки ролей не перечисляют новые скиллы и дублируют правила | `agents/*.md` | Точка входа, обязательные скиллы и границы актуальны | `check_harness.py`, P05-02 | W4 |
| E-06 | Правила отчёта не различают первичную поставку и малое изменение | `pm-report/SKILL.md` | Объём отчёта соразмерен изменению; архитектура — по факту | P08-05 | W4 |
| E-07 | Границы обратной разработки не согласованы с маршрутами | `developer-reverse-engineering/SKILL.md`, `references/*` | AS IS — исследование, TO BE — проектирование, приёмка — PM; критерии проектные | P04-01, P08-05 | W4 |

## F. Автоматизация и CI

| ID | Проблема | Файлы | Требование | Проверка | Волна |
|---|---|---|---|---|---|
| F-01 | Ручные последовательности Git и проверок | `developer-implement/SKILL.md`, `developer-ci/SKILL.md` | Штатные операции с проверками, повторным запуском и отчётом | A01, A02, E08 | W3 |
| F-02 | Нет общей операции проверки окружения | все скиллы сборки и стендов | `doctor` возвращает совместимость и источники | U03, U04, P04-02 | W2 |
| F-03 | Шаблоны CI допускают публикацию при пустой или неполной матрице | `developer-ci/templates/{ci,release}.yml` | Публикация только после успеха всех обязательных платформ | A04, P08-04 | W6 |
| F-04 | Нет проверки монотонности и аннотированности тега, первый релиз теряет корневой коммит | `release.yml`, `developer-release/scripts/release-notes.mjs`, `references/release-cycle.md` | Полный набор проверок версии и диапазона | N11, E10 | W6 |
| F-05 | Артефакты desktop ищутся в `target/release` при внешнем каталоге сборки | `ci.yml`, `release.yml` | Маршрут артефактов задаётся проектом и проверяется | W6.03 | W6 |
| F-06 | Вспомогательные скрипты CI отсутствуют в поставке | `ci.yml`, `release.yml` | Шаблон самодостаточен или явно перечисляет проектные зависимости | W6.02 | W6 |
| F-07 | Таймауты заданий расходятся с ограничениями среды | `ci.yml`, `release.yml`, `developer-ci/references/gitea-actions.md` | Таймауты выводятся из профиля и ограничений раннера | W6.02 | W6 |
| F-08 | Ожидание и разбор CI выполняются вручную | `developer-ci/SKILL.md`, `references/gitea-actions.md` | Операции статуса, ожидания и диагностики | A03, P07-02 | W6 |
| F-09 | Скрипты инфраструктуры не имеют общего контракта | `infra-*/scripts/*`, `tests/cloud/*` | Единые операции inspect/plan/apply/verify с идемпотентностью | P03-04, P03-08, N12 | W5 |

## G. Оснастка проверок

| ID | Проблема | Файлы | Требование | Проверка | Волна |
|---|---|---|---|---|---|
| G-01 | Шаблон shell в раннере допускал произвольный `python3 -c` | `tests/harness_runner.py` | Чекеры только по абсолютному пути; аудит трассы | `tests/test_harness_runner.py` | W0 — закрыто |
| G-02 | В режиме `matrix` офисные инструменты оставались разрешёнными | `tests/harness_runner.py` | Офисные инструменты запрещены в обоих режимах | `tests/test_harness_runner.py` | W0 — закрыто |
| G-03 | `tool_blocked` засчитывался без попытки вызова | `tests/harness_runner.py` | Зачёт только при состоявшемся отказе | `tests/test_harness_runner.py` | W0 — закрыто |
| G-04 | Сквозной сценарий принимал вердикт по проектированию | `tests/scenarios/C01-full-chain.json` | Приёмка реализации после доставки обоих исполнителей | C01, P08-03 | W0 — закрыто |
| G-05 | Триггеры проверяются одним скиллом от `build` | `tests/run_trigger_evals.py`, `methodologist-skill-creator/SKILL.md` | Выбор из полного дерева целевой ролью; сравнение с явной загрузкой | W7.01 | W7 |
| G-06 | Наборы триггеров и evals есть не у всех скиллов | `tests/skills/` | У каждого скилла положительные и близкие отрицательные примеры | W7.01 | W7 |
| G-07 | Нет сценариев для ролей methodologist, meta, monitoring | `tests/scenarios/` | Поведение всех ролей проверяется | P05-*, P06-*, P07-* | W7 |
| G-08 | Сверка фактов сравнивает строки, а не смысл | `tests/facts_inventory.py`, `docs/processes/facts-dropped.md` | Переносы и удаления классифицированы; проектные данные не возвращаются ради проверки | ревью W1.09 | W1 |

## Сводка

| Категория | Пунктов | Закрыто в W0 |
|---|---|---|
| A. Проектные зависимости | 9 | 0 |
| B. Целостность | 11 | 0 |
| C. Версии | 5 | 0 |
| D. Безопасность | 5 | 0 |
| E. Процесс | 7 | 0 |
| F. Автоматизация | 9 | 0 |
| G. Оснастка | 8 | 4 |
