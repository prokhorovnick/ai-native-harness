# Отчёт: релизный цикл и CI/CD в скиллах (2026-12-24)

Статус: оформление и **живой пилот на `aidi-*` выполнены** (2026-12-24); подробности — `pilot-ci-report.md`.

## Что сделано

- Добавлен скилл `skills/developer/developer-release/`:
  - `SKILL.md` — релизный цикл, роли, правила, ограничения;
  - `references/release-cycle.md` — процедура обычного релиза, hotfix, отката, release notes и чек-лист;
  - `scripts/release-notes.mjs` — генерация release notes из Conventional Commits между тегами.
- Обновлён `skills/developer/developer-ci/`:
  - `SKILL.md` — решения пользователя: Gitea Actions на своих раннерах, trunk-based, merge commit, SemVer из тега `vX.Y.Z`, Conventional Commits, матрица платформ из knowledge, Gitea Releases, Vault, `ci` без sudo, условный Windows-раннер;
  - `references/version-convention.md` — версия из тега, проверки SemVer/`main`/монотонности, hotfix, неизменяемость тегов;
  - `references/gitea-actions.md` — ветка `main`, workflow `ci-check`/`ci-release`, Gitea Release, защита ветки и тегов;
  - `references/platform-tests.md` — процедура тестирования iOS, Android, Linux, Windows, macOS (сборка + smoke, команды, ограничения);
  - `references/runners.md`, `references/dispatcher.md` — матрица платформ, условный Windows-раннер, Vault/tools-сервер;
  - `templates/ci.yml`, `templates/release.yml` — шаблоны workflow MR и тега.
- Обновлены `skills/design/design-enterprise/SKILL.md` и `skills/infra/infra-stand-{linux,macos,windows}/SKILL.md`: tools-сервер, раннеры `ci-*`, Vault, матрица платформ, мобильные сборки на существующих macOS/Linux-стендах, Windows-раннер по требованию.
- В `skills/tree.json` добавлен `developer-release`; `skills/TREE.md` и `README.md` перегенерированы.

## Проверки

| Проверка | Результат |
|---|---|
| `python3 tests/build_docs.py --check` | OK |
| `python3 skills/methodologist/methodologist-harness-guard/scripts/check_skills.py` | OK, 29 скиллов (3 предупреждения по длине старых справочников) |
| `python3 -m unittest discover -s tests -p 'test_*.py'` | OK, 60 тестов (включая `test_release_notes.py`) |
| `python3 skills/methodologist/methodologist-harness-guard/scripts/check_harness.py` | OK: состав ролей и права в порядке |

## Что проверено и что нет

- ✅ `release-notes.mjs` проверен unit-тестом: группировка Conventional Commits, исключение коммитов до предыдущего тега, предупреждение о нестандартных коммитах.
- ✅ Структура, бюджеты и ссылки скиллов проверены `check_skills.py`; шаблоны workflow и процедуры платформ статически согласованы со скиллами.
- ✅ Живой пилот 2026-12-24: Gitea 28.5.0 + Vault 2.2.3 + `ci-wake` на `aidi-ss-01`; раннеры `ci-linux`/`ci-macos`/`ci-windows` на стендах; MR #1/#2 (merge commit), теги `v0.1.0`/`v0.1.1`, автоматические Gitea Releases с артефактами linux/android/macos/windows и release notes; hotfix и откат на `v0.1.0`; секрет Vault читается без раскрытия; все стенды `SHUTOFF`.
- 📄 iOS smoke в симуляторе от пользователя `ci` не завершён (`bootstatus` завис на `Waiting on BackBoard`); iOS исключён из `RELEASE_PLATFORMS` и не считается проверенным — `pilot-ci-report.md`, `state/pilot/ios-limitation.txt`.
- 📄 Реальные устройства, подпись, магазины, arm64 redroid, staging/prod-деплой — вне этапа.

## Ресурсы

Новых ВМ, DNS-записей и изменений на стендах не создавалось; стенды `aidi-vm-*` — `SHUTOFF`, `aidi-ss-01` — Active без изменений. Стоимость новых ресурсов: 0 ₽.

## Осталось

1. Выделить tools-сервер (Gitea + Vault + k3s/диспетчер) с фиксацией стоимости.
2. Развернуть раннеры на проектных стендах и выполнить пилот MR → merge → тег → Gitea Release → hotfix → откат.
3. Проверить smoke iOS Simulator и Android redroid внутри CI-джоб.
