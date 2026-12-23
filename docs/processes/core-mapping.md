# Привязка процессов к скиллам

Статус: ядро, проектирование, реализация и инфраструктура переведены на новые инструкции (W1–W3). Настольные сценарии процессов — `scenarios.md`; фактические прогоны — `w1-report.md` и `final-report.md`.

| Процесс/процедура | Канонический скилл | Владелец |
|---|---|---|
| Маршрутизация, переходы, блокеры | office-process | PM |
| P01, координация P02–P06, P08 | pm-process | PM |
| Итоговый отчёт | pm-report | PM |
| S01 | office-plans | PM |
| S02 | office-secrets | Исполнитель операции |
| S03 | office-knowledge | Автор результата |
| Проектирование P02/P03 | design-research, design-ui, design-solution-arch, design-component-specs, design-enterprise | Designer |
| Исполнение P02 | developer-implement, developer-ci, developer-reverse-engineering | Developer |
| Исполнение P03 | developer-deploy, infra-* | Developer |
| P05 | methodologist-harness-guard, methodologist-skill-creator | Methodologist |
| Испытания харнесса | methodologist-process-tests | Methodologist |
| P06 | Роль meta | Meta |

## Что сделано

- **W1:** восемь скиллов PM сведены в `pm-process`; общие правила вынесены в `office-*`; роли переписаны в карточки; добавлена матрица скиллов и офисных инструментов; каталоги перенесены по доменам.
- **W2:** заполнен `design-component-specs`, добавлены `design-research`, `developer-implement`, `developer-deploy`; сжаты `design-ui`, `design-solution-arch`, `design-enterprise`, `developer-ci`, `developer-reverse-engineering` (метод вынесен в справочник).
- **W3:** `infra-cloudcore` и `infra-serverspace` получили ранбуки с контрактом шага и скрипты `cc.py`/`ss.py`; `infra-llm-proxy` разнесён на ранбуки и справочники; добавлен общий `infra-stand`; дублирование между стендами снято; выведенные из состава инструкции удалены.

## Правила, которые сохраняются

- Внутренние имена каталогов стендов (`manage-linux`, `manage-windows`, `manage-macos` в `~/.config`, `~/.local/share`, `/etc`, `/run`, `/var/tmp`) исторические: их читают скрипты и мосты. Переименование каталогов не выполнялось.
- Ранбуки Windows и macOS-стендов оставлены в прежнем виде (`references/deploy.md`, `references/from-scratch.md`): к контракту шага приведён только Linux-стенд.
- Проверки `check_plan.py`, `check_task.py`, `check_skills.py`, `check_harness.py` — статические; они не ограничивают инструменты агента.
