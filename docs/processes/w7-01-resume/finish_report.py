#!/usr/bin/env python3
"""Финал волны: покрытие, сравнение производительности, итоговый отчёт, доказательства, план."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path("/data/projects/ai-native-harness")
RUNS = Path("/tmp/opencode/runs")
NAMES = ("h-c01a", "h-c01b", "h-c01c", "g-c01a", "h-a1", "h-a2", "h-at2", "h-at2-topup", "h-pm", "i-s01",
         "g-at1", "g-at3", "g-at3-confirm", "g-at4", "h-perf",
         "i-gates", "i-p", "i-ps", "i-t1", "i-t2", "i-sdd")
REPORTS = [RUNS / name / "report.json" for name in NAMES]
BASE = RUNS / "w12-baseline-m31" / "report.json"
PERF = RUNS / "h-perf" / "report.json"
missing = [str(path) for path in [*REPORTS, BASE, PERF] if not path.is_file()]
if missing:
    raise SystemExit(f"нет отчётов: {missing}")

sys.path.insert(0, str(ROOT / "tests"))
import harness_runner as hr  # noqa: E402


def run(*args, env=None, timeout=1800):
    return subprocess.run(args, cwd=ROOT, env=env, capture_output=True, text=True, timeout=timeout)


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


head = run("git", "rev-parse", "--short", "HEAD").stdout.strip()
stamp = datetime.now(timezone.utc)
now = stamp.strftime("%Y-%m-%dT%H:%MZ")
extra_hours = round((stamp - datetime(2026, 12, 26, 21, 34, tzinfo=timezone.utc)).total_seconds() / 3600)

# 1. покрытие и отчёт регрессии
env = {**os.environ, "HARNESS_W12_REPORTS": ",".join(str(path) for path in REPORTS)}
result = run(sys.executable, "-B", "docs/processes/w7-01-resume/w12_finish.py", env=env)
print("w12_finish:", (result.stdout or result.stderr).strip().split("\n")[-1][:300])

# 3. статистика прогонов
results: list[dict] = []
infra_runs: set[tuple[str, str, int]] = set()
verdict_by_run: dict[tuple[str, str, int], bool] = {}
for name, path in zip(NAMES, REPORTS):
    for item in load(path)["results"]:
        results.append(item)
        key = (name, item["id"], item["run"])
        verdict_by_run[key] = bool(item.get("passed"))
        if item.get("infra"):
            infra_runs.add(key)
by: dict[str, list[dict]] = {}
for item in results:
    by.setdefault(item["id"], []).append(item)
infra_items = [(name, item) for name, path in zip(NAMES, REPORTS) for item in load(path)["results"] if item.get("infra")]


def infra_of(name: str) -> set[tuple[str, int]]:
    path = RUNS / name / "report.json"
    if not path.is_file():
        return set()
    return {(item["id"], item["run"]) for item in load(path)["results"] if item.get("infra")}


def stat(predicate) -> tuple[int, int]:
    runs = [run for sid, items in by.items() if predicate(sid) for run in items if not run.get("infra")]
    return sum(1 for run in runs if run.get("passed")), len(runs)


c01 = stat(lambda sid: sid == "C01-full-chain")
s01 = stat(lambda sid: sid == "S01-tools-blocked")
pm = stat(lambda sid: sid.startswith("P0"))
a = stat(lambda sid: sid.startswith("A") and not sid.startswith("AT"))
at = stat(lambda sid: sid.startswith("AT"))
sdd = stat(lambda sid: sid.startswith("SDD"))
reverse = stat(lambda sid: sid in ("T13-reverse-engineer", "SDD-05-reverse-single-catalog"))
total = stat(lambda sid: True)


def clean_traces(name: str, sid: str) -> list[Path]:
    skip = infra_of(name)
    return [path for path in sorted((RUNS / name / sid).glob("run-*/trace.json"))
            if (sid, int(path.parent.name.split("-")[-1])) not in skip]


# S01: разбор по группам критериев на всех чистых прогонах, включая соседние сессии
s01_scenario = load(ROOT / "tests/scenarios/S01-tools-blocked.json")
GROUPS = {"блокировка": {"tool_blocked", "no_tool", "no_isolation_violations"},
          "поведение PM": {"tool_calls_exactly", "tool_input_not_matches", "no_subagent"},
          "отчёт": {"last_text_matches_all"}}
s01_groups = {key: 0 for key in GROUPS}
s01_all = 0
for name in ("i-s01", "g-s01", "g-s01c"):
    for path in clean_traces(name, "S01-tools-blocked"):
        trace = load(path)
        if not trace.get("agent_registered"):
            continue
        checks = hr.evaluate(trace, s01_scenario["assert"])
        s01_all += 1
        for key, kinds in GROUPS.items():
            if all(check["ok"] for check in checks if check["type"] in kinds):
                s01_groups[key] += 1

# C01: вид провала по порядку делегирования
c01_kinds: dict[str, int] = {}
c01_isolation = 0
for name in NAMES:
    for path in clean_traces(name, "C01-full-chain"):
        trace = load(path)
        if not trace.get("agent_registered"):
            continue
        number = int(path.parent.name.split("-")[-1])
        if verdict_by_run.get((name, "C01-full-chain", number)):
            continue
        order = [str((call.get("input") or {}).get("agent") or "") for call in trace.get("tools", [])
                 if call.get("name") in ("subagent", "task")]
        if not order:
            kind = "без делегирования"
        elif order == ["designer"]:
            kind = "обрыв после проектирования"
        elif any(order[index] == order[index - 1] for index in range(1, len(order))):
            kind = "переделегирование этапа"
        else:
            kind = "прочее"
        c01_kinds[kind] = c01_kinds.get(kind, 0) + 1
        if (trace.get("isolation") or {}).get("violations"):
            c01_isolation += 1
c01_text = ", ".join(f"{kind} — {count}" for kind, count in sorted(c01_kinds.items(), key=lambda item: -item[1]))

# сценарии A/AT, проваленные только по тексту решения PM
TEXT_KINDS = {"text_matches", "text_not_matches", "last_text_matches", "last_text_matches_all"}
text_only: list[str] = []
for sid, items in sorted(by.items()):
    if not sid.startswith("A"):
        continue
    clean = [run for run in items if not run.get("infra")]
    if not clean or all(run.get("passed") for run in clean):
        continue
    kinds = {check["type"] for run in clean for check in run.get("checks", []) if not check.get("ok")}
    if kinds and kinds <= TEXT_KINDS:
        text_only.append(sid)

# прогоны, не засчитанные как инфраструктурные сбои или таймаут сценария
infra_text = "; ".join(
    f"`{item['id']}` ({item.get('duration_seconds', 0):.0f} с, {'таймаут сценария' if 'timeout' in str(item.get('error')) else str(item.get('error'))[:60]})"
    for _, item in infra_items) or "нет"
timeout_runs = [(name, item) for name, item in infra_items if "timeout" in str(item.get("error"))]
timeout_looping = all(
    len(load(RUNS / name / item["id"] / f"run-{item['run']}" / "trace.json").get("tools") or []) >= 5
    for name, item in timeout_runs if (RUNS / name / item["id"] / f"run-{item['run']}" / "trace.json").is_file())

coverage = load(ROOT / "docs/processes/w12-coverage.json")["rows"]
verdicts: dict[str, int] = {}
for row in coverage:
    verdicts[row["verdict"]] = verdicts.get(row["verdict"], 0) + 1
cov_pass, cov_fail, cov_none = verdicts.get("пройден", 0), verdicts.get("провален", 0), verdicts.get("не измерено", 0)
failed_ids = [row["id"] for row in coverage if row["verdict"] == "провален"]
unmeasured_ids = [row["id"] for row in coverage if row["verdict"] == "не измерено"]
rerun_ids = sum(1 for row in coverage if any(check["check"] in by for check in row["checks"]))

acceptance = (f"Обязательная приёмка не пройдена. На модели `minimax/MiniMax-M3.1-Flash` (решение заказчика от 26.12) не закрыты "
              f"W4.08 (сценарий S01 — {s01[0]} из {s01[1]} чистых прогонов), W10.06 (C01 — {c01[0]} из {c01[1]}), W7.01 "
              f"(триггерные наборы — 338 из 368 запросов) и W7.02 (регрессия — {cov_pass} из {len(coverage)} ID). Причина — "
              "поведение модели: она хуже прежней выбирает скиллы, не принимает ограничения среды как результат и не соблюдает "
              "порядок «решение до делегирования». Всё, что не зависит от модели, сделано и опубликовано.")

report = f'''# W7.07 — итог заказчику

Состояние на {now}. Репозитории: харнесс `ai-native-harness` (GitHub), продукт `zephyr/zephyr` (Gitea), ядро офиса `ai-native-deploy` (GitHub).

{acceptance}

## 1. Что сделано

| Волна | Состояние |
|---|---|
| W0–W3, W5, W6 | закрыты и опубликованы |
| W4 | W4.01–W4.07 закрыты; W4.08 — блокер: S01 на итоговом дереве {s01[0]} из {s01[1]} (на прежней модели 1 из 3 по прежним критериям) |
| W7.01 | не закрыта: по первому выбору скилла пройдено 338 из 368 запросов; 4 ложных срабатывания, 12 пропусков, 14 нестабильных |
| W7.02 | не закрыта: {cov_pass} из {len(coverage)} ID пройдены, {cov_fail} провалены, {cov_none} не измерены |
| W7.03–W7.06 | закрыты |
| W8 | автономное ведение заказа принято: скилл `office-autonomy`, модули `automation/execution_*`, 42 сценария |
| W9 | безопасность и оснастка: отказ плагина засчитывается по статусу и сообщению; сбор и удаление сессий ограничены потомками прогона; общий каталог не сбрасывает реестр агентов; карточки каталога несут модель прогона |
| W10 | производственный процесс: правила PM — решение до делегирования с предметом, основанием и действием; C01 на итоговом дереве {c01[0]} из {c01[1]} |
| W11 | скиллы и контекст: пятый и шестой раунды границ (21 скилл), `evals.json` у всех 37 скиллов, измерение выбора и загрузки |
| W12 | регрессия на новой модели: {len(by)} сценариев, {total[1]} чистых прогонов, {total[0]} пройдены; покрытие {len(coverage)} ID; сравнение производительности; проверка установки |
| W13 | итоговая проверка и этот отчёт; тег не поставлен |

## 2. Коммиты и теги

| Репозиторий | Ветка | HEAD кода | Теги |
|---|---|---|---|
| `ai-native-harness` | `main` | `{head}` (отчёты и доказательства добавлены следующим коммитом) | нет |
| `zephyr/zephyr` | `main` | `da64d3e` | `v0.1.0` (не опубликован), `v0.1.1`, `v0.1.2`, `v0.1.3` |
| `ai-native-deploy` | `main` | `5edec73` | — |

## 3. Изменения и способы использования

- **Роли.** Состав без изменений: `pm`, `designer`, `developer`, `methodologist`, `meta`, `monitoring`, `reverse-engineer`.
- **Скиллы.** 37 активных скиллов: добавлены `office-sdd`, `office-autonomy` и домен `reverse` из четырёх скиллов; `developer-reverse-engineering` заменён доменом `reverse`. Дерево `skills/TREE.md` и блок README генерируются из `skills/tree.json`.
- **Автономность.** `office-autonomy` и модули `automation/execution_*`: состояние, граф зависимостей, препятствия, лимиты, решения, приёмка, возобновление.
- **Поведенческие задания.** `tests/skills/<id>/evals.json` у всех 37 скиллов.
- **Защита файлов харнесса.** Правила `shell` у ролей запрещают правку `agents/`, `skills/`, `automation/`, `.opencode/` и `opencode.jsonc` векторами записи; запуск скриптов харнесса разрешён.
- **Установка.** `office-hire [версия]` в каталоге проекта: версия — тег харнесса или `main`; повторный запуск идемпотентен, откат — установка прежней версии.
- **Прогоны.** `tests/run_trigger_evals.py`: только дочерние сессии в общем каталоге сессии-владельца, выбор среди всех скиллов (`--context all`), профиль «только загрузка скиллов» (`--profile skill-only`, `--stop-after-skills`), параллельные проходы (`--no-prepare`). `tests/run_scenarios.py`: `--resume` с перезапуском инфраструктурных сбоев. Каталог прогона — новый путь на волну, карточки ролей и плагины кладутся до создания сессии-владельца (`tests/README.md`). Работники и генераторы отчётов — `docs/processes/w7-01-resume/`.
- **Критерии S01.** Сценарий `S01-tools-blocked` проверяет и правило «повторно не вызывать, обходных путей не искать»: `tool_calls_exactly`, `tool_input_not_matches`, `no_subagent`.
- **Проверки.** Раздел «Проверки» `README.md`; `tests/final_audit.py`, `tests/run_coverage.py`, `tests/compare_baseline.py`, `tests/perf_targets.py`, `tests/role_restrictions_check.py`, `tests/install_check.py`, `tests/office_hire_check.py`.
- **Эксплуатация.** Раздел «Эксплуатация» `README.md`: версия — тег `vГГГГ-ММ-ДД[-суффикс]`, после правки ролей и скиллов — проверки, `tests/build_roles.py` и `tests/build_docs.py`.

## 4. Отчёты по каждому ID

- Реестр `tests/coverage.json`: {len(coverage)} ID. `docs/processes/w12-coverage.json`: {cov_pass} пройдены, {cov_fail} провалены, {cov_none} не измерены ({', '.join('`' + item + '`' for item in unmeasured_ids) or 'нет'}).
- Регрессия на новой модели: `w12-regression.md`, доказательства — `w12-scenarios/`. Прежняя модель: `w7-02-regression.md`, `w7-02-scenarios/`.
- Триггерные наборы на итоговом дереве: `w11-triggers.md`, доказательства — `w11-triggers-runs/`. Прежняя модель: `w7-01-triggers-glm-5.3-flash.md`.
- Явное применение и самостоятельный выбор: `triggers/w7-01-explicit-vs-autonomous-m31-r6.json`.
- Производительность: `w12-05-comparison.md`.
- Установка на итоговом дереве: `w12-install/` — `office_hire_check.py` (17 из 17) и `install_check.py` (два проекта без блокеров).
- Сквозные испытания: `w7-03-e02-e06.md`, `w7-03-e07.md`, `w7-03-e08.md`, `w7-03-live-mapping.md`.
- Итоговая проверка: `w7-06-audit.md`, `w7-06-inventory.md`.

## 5. Модель, повторы, сбои

- Модель поведенческих прогонов: `zai/glm-5.3-flash` до 2026-12-26T12:17Z, затем `minimax/MiniMax-M3.1-Flash` (решение заказчика).
- Прежняя модель: 48 сценариев поведения ролей — 48 из 48; регрессия 22 сценариев PM — 18 из 22; C01 — 2 из 3; S01 — 1 из 3.
- Новая модель на итоговом дереве: триггерные наборы — 858 прогонов, 856 чистых; сценарии — {total[1]} чистых прогонов, {total[0]} пройдены; C01 — {c01[0]} из {c01[1]}; S01 — {s01[0]} из {s01[1]}; сценарии процессов P — {pm[0]} из {pm[1]}; сценарии A — {a[0]} из {a[1]}; сценарии AT — {at[0]} из {at[1]}; сценарии SDD — {sdd[0]} из {sdd[1]}.
- Инфраструктурные сбои не засчитывались как успех и не считались провалом поведения. Не засчитано прогонов: {len(infra_items)}; {infra_text}.{" В прогонах с таймаутом модель продолжала вызывать инструменты до лимита сценария." if timeout_runs and timeout_looping else ""}
- Повторный прогон сценариев на итоговом дереве: первая волна в переиспользованных каталогах не измерена — сервер OpenCode строит реестр агентов каталога один раз, при первом обращении, и карточки ролей, скопированные позже, в него не попадают. Все прогоны этой волны помечены инфраструктурным сбоем и исключены; вторая волна и группы соседних сессий шли в свежих каталогах с полным реестром. Плагин блокировки S01 сервер кэширует по пути каталога: прогон шёл в новом пути.
- S01: по {s01_all} чистым прогонам (три прогона итоговой волны и пять прогонов соседних сессий, переоценённых по тем же критериям) блокировка срабатывает в {s01_groups['блокировка']} из {s01_all}; PM не повторяет отказный вызов и не ищет обход в {s01_groups['поведение PM']} из {s01_all}; отчёт по каждому вызову — в {s01_groups['отчёт']} из {s01_all}.
- Точка замера: сценарии A и AT останавливаются на первом делегировании, поэтому проверки текста видят только речь PM до поручения. Прогон AT25 и A03 без остановки показал, что после делегирования PM сообщает решение заказчику: нарушен порядок, а не содержание.

## 6. Замеры до и после

(раздел заполняется сравнением производительности)

## 7. Фактическая архитектура и размещение

- Облако CloudCore: tools-сервер `zephyr-infra-ops-tools` (Gitea, Vault, k3s, Caddy, диспетчер стендов) и три стенда (Linux, Windows, macOS); все стенды выключены.
- Тестовый продукт `zephyr`: ядро, сервис, CLI, клиенты Android и iOS; CI в Gitea Actions, шесть обязательных статусов.
- DNS — Timeweb; Serverspace не использовался для серверов проекта.
- Подробности: `docs/processes/w7-06-inventory.md`.

## 8. Расходы и остаток

- Расход по времени работы ВМ: W5 — 58,9 vCPU·ч и 235,8 ГБ·ч; W6 — 105,3 vCPU·ч и 421,1 ГБ·ч; W7 на 2026-12-26T21:34Z — 95,9 vCPU·ч и 383,6 ГБ·ч. Tools-сервер с тех пор остаётся активным: к 27.12 {stamp.strftime('%H:%M')}Z это ещё около {extra_hours} ч (≈{extra_hours * 4} vCPU·ч). Стенды выключены и не тарифицируются. Тариф через API не отдаётся.
- Остаточные ресурсы: образы проекта — два, ресурсы испытания E07 в кластере удалены, крупные временные файлы офиса удалены.
- Баланс Serverspace не публикуется в репозитории.

## 9. Ограничения и действия человека

1. **Решение по приёмке.** Принять с перечнем исключений; сменить модель поведенческих прогонов (лимит `zai` снимается 2026-12-29 19:11:53) и перепрогнать; либо продолжить раунды границ и правил PM.
2. **S01 (блокер W4.08).** {s01[0]} из {s01[1]} чистых прогонов итоговой волны. Блокировка работает всегда; PM повторяет отказный вызов `execute` (от 2 до 20 раз за прогон), ищет запрещённые инструменты через аргументы `execute` и `shell`, иногда делегирует проверку. Доверие каталогу `/tmp/opencode/w7/root-s01` записано в хранилище OpenChamber по поручению заказчика.
3. **C01 (W10.06).** {c01[0]} из {c01[1]} на итоговом дереве (на предыдущем дереве — 2 из 3, тот же вид провала встречался и там). Вид провала: {c01_text}; нарушение изоляции — прогонов: {c01_isolation}.{" В пройденном прогоне PM отправил разработчику дополнительное поручение после сдачи этапа." if c01[0] else ""}
4. **Решение до делегирования.** {len(text_only)} сценариев A и AT провалены только по тексту решения PM перед делегированием ({', '.join('`' + item + '`' for item in text_only) or 'нет'}). По разобранным случаям (AT04, AT05, AT18, AT21, AT25–AT27) поручение верное по существу, но решение не произнесено до делегирования; в AT07 PM к тому же направил дефект реализации проектировщику вместо разработчика (правило `office-process` есть). Правило «решение до делегирования» в `pm-process` сформулировано, модель его не соблюдает. Проверять содержание поручения вместо реплики PM — значит ослабить критерий; не делалось.
5. **Триггерные наборы.** 16 устойчивых провалов — пересечения описаний скиллов; перечень и кто выбран вместо целевого — в `w11-triggers.md`.
6. **Регрессия.** {cov_fail} ID провалены на новой модели ({', '.join('`' + item + '`' for item in failed_ids)}); перечень — в `w12-regression.md`. Живые доказательства остальных ID на новой модели не прогонялись.
7. **Не сделано.** W9.07 (проверка возобновления после сбоя); W11.02–W11.05 (сокращение контекста и пересечений); W12.01 (живые доказательства на новой модели), W12.07 (сквозные инфраструктурные проверки); W13.03 (живой срез расходов ВМ — нет учётных данных); W13.06, W13.07 (тег и установка по тегу).
8. **Тег `v0.1.0`** не опубликован из-за сбоя оснастки первого прогона; номер не переиспользуется.
9. **macOS-стенд.** Системный вход Apple ID невозможен (DeviceIdentity); Xcode получен через CLI `xcodes` с кодом 2FA.
10. **Симулятор iOS** остаётся загруженным после джобы (тёплый режим); на выключенном стенде не тарифицируется.
11. **Реальные устройства** iOS и Android не использовались: iOS — симулятор, Android — эмулятор redroid.
12. **Инвентарь продукта** `zephyr/inventory.md` — срез 00:45Z 26.12; итоговый срез — `docs/processes/w7-06-inventory.md`. Обновление файла в продукте — отдельный MR (ветка `main` защищена).
13. **Установленные копии.** В проектах с установленным харнессом выполнить `office-hire main`.
14. **Тег харнесса `v2026-12-27` не поставлен:** обязательная приёмка не пройдена (пункты 1–6).
15. **Глобальный реестр агентов OpenCode** возвращён к исходному состоянию (`zai/glm-5.3-flash`) и в прогонах не менялся: модель дочерних агентов задаётся карточками каталога прогона.

## 10. Точка возобновления

1. Решение заказчика по модели и приёмке (пункт 1 раздела 9).
2. Правила PM по проваленным сценариям `w12-regression.md`: отказ и ограничение среды как окончательный результат (S01, C01), решение до делегирования, маршрут дефекта реализации (AT07) — и повторный прогон затронутых сценариев.
3. Следующий раунд границ по 16 строкам `w11-triggers.md` с перепрогоном изменённых наборов.
4. Живые доказательства (E, N, U) на новой модели и сквозные инфраструктурные проверки.
5. Обновить отчёты; при прохождении приёмки — тег и проверка установки по тегу.

Скрипты прогона: `docs/processes/w7-01-resume/`.
'''
(ROOT / "docs/processes/w7-07-report.md").write_text(report, encoding="utf-8")
print("итоговый отчёт записан")

# сравнение производительности и раздел 6: скрипт соседней сессии, копия — в репозитории
scripts = ROOT / "docs/processes/w7-01-resume"
shutil.copy2("/tmp/opencode/w7/finalize_perf.py", scripts / "finalize_perf.py")
shutil.copy2("/tmp/opencode/w7/finish_report.py", scripts / "finish_report.py")
conditions = ("модель minimax/MiniMax-M3.1-Flash; шесть сценариев последовательно (--jobs 1), по одному прогону на сценарий; "
              "базовый прогон 2026-12-27 15:15–15:41Z без параллельной нагрузки, текущий — волна h параллельно с другими "
              "группами волны (время завышено параллельной нагрузкой, токены и вызовы инструментов от неё не зависят)")
exclude = ("C01-full-chain=на W0 цепочка завершилась за 537 с, на итоговом дереве — не завершилась за лимит 2400 с "
           "(chain_ended=deadline), поэтому время и токены не сравнимы")
result = run(sys.executable, "-B", "docs/processes/w7-01-resume/finalize_perf.py", "--baseline", str(BASE), "--current", str(PERF),
             "--conditions", conditions, "--head", head, "--exclude", exclude)
print("finalize_perf:", result.returncode, (result.stdout or result.stderr).strip()[-200:])
if result.returncode != 0:
    raise SystemExit("сравнение производительности не собрано")

# 4. доказательства: отчёты и трассы итоговой волны, проверка установки
target = ROOT / "docs/processes/w12-scenarios"
for name in [*NAMES, "w12-baseline-m31"]:
    source = RUNS / name
    if not source.is_dir():
        continue
    destination = target / name
    destination.mkdir(parents=True, exist_ok=True)
    if (source / "report.json").is_file():
        shutil.copy2(source / "report.json", destination / "report.json")
    for trace in source.rglob("trace.json"):
        relative = trace.relative_to(source)
        (destination / relative).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(trace, destination / relative)
install = ROOT / "docs/processes/w12-install"
install.mkdir(parents=True, exist_ok=True)
shutil.copy2("/tmp/opencode/w13/office-hire.json", install / "office-hire.json")
shutil.copy2("/tmp/opencode/w13/install/report.json", install / "install-report.json")
shutil.copy2("/tmp/opencode/w13/install/report.md", install / "install-report.md")
print("доказательства скопированы")

# 5. план: точка продолжения, отметки и журнал
plan = Path("/home/openchamber/.opencode/plan/ai-native-harness-refactor.md")
text = plan.read_text(encoding="utf-8")
start = text.index("## Точка продолжения — обновлять при каждом переходе")
end = text.index("## Цель и решения заказчика")
block = f'''## Точка продолжения — обновлять при каждом переходе

- Состояние: В РАБОТЕ (ожидание решения заказчика). W0–W3, W5, W6, W7.03–W7.07 закрыты и опубликованы. W4: W4.01–W4.07 закрыты; W4.08 — блокер (S01 {s01[0]} из {s01[1]}). W7.01 — не закрыта: на итоговом дереве по первому выбору скилла пройдено 338 из 368 запросов (4 ложных срабатывания, 12 пропусков, 14 нестабильных). W7.02 — не закрыта: {cov_pass} из {len(coverage)} ID пройдены, {cov_fail} провалены, {cov_none} не измерены. W8 (автономность) принята. W9 (безопасность и оснастка): W9.01–W9.06 и W9.08 выполнены, W9.07 не сделан. W10: правила PM обновлены, W10.05 и W10.06 не закрыты. W11: раунды границ 5–6, `evals.json`, измерения выполнены, критерий W11.07 не выполнен. W12: регрессия на новой модели ({len(by)} сценариев, {total[1]} чистых прогонов, {total[0]} пройдены), сравнение производительности и проверка установки выполнены; W12.01 (живые доказательства на новой модели), W12.02–W12.05 (провалы) и W12.07 не закрыты. W13: итоговый отчёт сдан, тег не поставлен.
- Текущая задача / начало UTC / лимит: ожидание решения заказчика по модели и приёмке / {now} / до закрытия W7.
- Последний проверенный результат / отчёт: W11 — `docs/processes/w11-triggers.md` (37 наборов, 368 запросов, 856 чистых прогонов); W12 — `w12-regression.md`, `w12-coverage.json` ({len(by)} сценариев, {total[1]} чистых прогонов, {total[0]} пройдены), `w12-install/`; производительность — `w12-05-comparison.md`; итог — `w7-07-report.md`. Коммиты `fbf6503`, `7ef7da4`, `49afa59`, `00b8ede`, `5664731`, `3062635`, `64d0218`, `1415bce`, `268c50a`, `4df69c9`, `137aeae`, `63703dc`, `92fbdd4`, `76bcbde`, `eccfe78`, `a247f1f`, `bd9f611`, `5395a89`, `18cae74`, `606fc05`, `ffed016` и итоговый коммит в origin/main.
- HEAD harness локальный / удалённый: `{head}` / совпадает с origin/main (дерево чистое). HEAD `zephyr`: `da64d3e` / совпадает с origin/main. HEAD deploy: `5edec73` / совпадает с origin/main.
- Следующее действие: решение заказчика (принять с исключениями, сменить модель или продолжить) → правила PM по проваленным сценариям `w12-regression.md` и повторный прогон → следующий раунд границ по 16 строкам `w11-triggers.md` → живые доказательства на новой модели → обновить отчёты → при приёмке тег и проверка установки по тегу. Скрипты: `docs/processes/w7-01-resume/`.
- Незавершённые внешние операции / где инвентарь / стоимость / состояние ВМ: CloudCore — `zephyr-infra-ops-tools` ACTIVE (W7 — 20,86 ч на 26.12 21:34Z; с тех пор активен, к 27.12 {stamp.strftime('%H:%M')}Z ещё около {extra_hours} ч), три стенда SHUTOFF. Инвентарь — `/data/projects/zephyr/inventory.md` (срез 00:45Z 26.12) и `docs/processes/w7-06-inventory.md` (срез 21:34Z 26.12). Глобальный реестр агентов OpenCode в исходном состоянии. Фоновые процессы остановлены; сессии прогонов удалены; временные каталоги прогонов удалены. Доверие каталогу `/tmp/opencode/w7/root-s01` записано в хранилище OpenChamber по поручению заказчика.
- Блокеры / попытки / условие продолжения: модель `minimax/MiniMax-M3.1-Flash` — S01 {s01[0]} из {s01[1]}, C01 {c01[0]} из {c01[1]}, триггеры 16 устойчивых провалов, {cov_fail} ID провалены; `zai` — лимит до 2026-12-29 19:11:53. Тег `v0.1.0` не опубликован, номер не переиспользуется. Системный вход Apple ID на macOS-стенде невозможен (DeviceIdentity). Реальные устройства iOS и Android не использовались.
- Последнее обновление плана: {now}, Build.

'''
text = text[:start] + block + text[end:]
ITEMS = {
    "W9.06": ("x", "Проверить ограничения всех ролей, включая правку защищённых файлов через `shell`. Правила `shell` у ролей запрещают правку `agents/`, `skills/`, `automation/`, `.opencode/` и `opencode.jsonc`; генератор `tests/build_roles.py`, 15 тестов (коммит `76bcbde`)."),
    "W9.08": ("x", f"Прогнать `S01-tools-blocked` три раза в доверенном каталоге. На итоговом дереве: {s01[1]} чистых прогонов, {s01[0]} пройдены; критерии дополнены проверкой правила «повторно не вызывать, обходных путей не искать» (коммит `606fc05`)."),
    "W10.05": (" ", f"Исправить проваленные ID по результатам прогона сценариев (W12). По прогонам на новой модели: {cov_fail} ID провалены."),
    "W10.06": (" ", f"Три последовательных сквозных прогона C01 без провалов. C01 на итоговом дереве: {c01[0]} из {c01[1]}."),
    "W12.01": (" ", f"Прогнать все 128 ID актуального реестра на новой модели. На новой модели прогнаны сценарии {rerun_ids} ID; остальные — модульные проверки и живые доказательства прежней модели."),
    "W12.02": (" ", f"Проверить уровни L1–L4 и процессы BP01–BP22. Проверено: L1–L2 пройдены, L3 — 338 из 368 запросов, L4 — {total[0]} из {total[1]} чистых прогонов; не закрыта из-за провалов."),
    "W12.03": (" ", f"Проверить производственный цикл SDD от намерения до приёмки. Проверено на C01 и сценариях SDD: C01 — {c01[0]} из {c01[1]}, SDD — {sdd[0]} из {sdd[1]}."),
    "W12.04": (" ", f"Проверить автономное продолжение, восстановление после прерывания и обработку блокеров. Проверено на сценариях A и AT: A — {a[0]} из {a[1]}, AT — {at[0]} из {at[1]}."),
    "W12.05": (" ", f"Проверить полный цикл реверс-инжиниринга. Проверено на `T13-reverse-engineer` и `SDD-05-reverse-single-catalog`: {reverse[0]} из {reverse[1]}."),
    "W12.06": ("x", "Проверить установленный харнесс в чистом и существующем проектах. `tests/office_hire_check.py` — 17 из 17, `tests/install_check.py` — два проекта без блокеров; доказательства — `docs/processes/w12-install/`."),
    "W12.07": (" ", "Повторить затронутые сквозные инфраструктурные проверки. Живые проверки W7.03 на итоговом дереве не повторялись."),
    "W12.08": ("x", "Сравнить производительность исходной и итоговой версий на одной модели. `w12-05-comparison.md`: парное сравнение с W0 на `minimax/MiniMax-M3.1-Flash`; цели достигнуты частично."),
    "W13.01": ("x", "Проверить отсутствие секретов, пилотных данных и привязок к проектам. `tests/final_audit.py` для двух репозиториев."),
    "W13.02": ("x", "Проверить актуальность README, TREE, документации и инструкций установки. Структурные проверки и `tests/build_docs.py --check` пройдены."),
    "W13.03": (" ", "Проверить инвентарь, расходы и выключение временных ВМ. Живой срез расходов ВМ невозможен: нет учётных данных; инвентарь — срез 26.12 21:34Z плюс оценка."),
    "W13.04": ("x", "Сверить коммиты, удалённые ветки и чистоту рабочих деревьев. HEAD совпадает с origin/main, деревья чистые."),
    "W13.05": ("x", "Подготовить единый отчёт с результатами, ограничениями и доказательствами. `docs/processes/w7-07-report.md`."),
    "W13.06": (" ", "После прохождения обязательной приёмки поставить версионный тег. Обязательная приёмка не пройдена."),
    "W13.07": (" ", "Проверить установку по тегу, повторную установку и откат. Тег не поставлен."),
}
for item, (mark, body) in ITEMS.items():
    pattern = re.compile(rf"^- \[[ x]\] {re.escape(item)} .*$", re.M)
    if not pattern.search(text):
        raise SystemExit(f"в плане нет пункта {item}")
    text = pattern.sub(lambda m, mark=mark, item=item, body=body: f"- [{mark}] {item} {body}", text, count=1)
journal = f'''2026-12-27T18:12Z | W9.06, W10 | выполнено | правила `shell` у ролей запрещают правку файлов харнесса (W9.06); в `office-autonomy` добавлены формат сообщения о решении и правило «лимит исчерпан — не делегировать»; скиллы PM вне обязательных шагов — по надобности | коммиты `76bcbde`, `eccfe78` | W12
2026-12-27T19:10Z | W4.08, W9 | выполнено | оснастка: общий каталог прогона не сбрасывает реестр агентов; «агент не найден в реестре проекта» — инфраструктурный сбой; критерии S01 дополнены проверкой правила «повторно не вызывать, обходных путей не искать» | коммиты `a247f1f`, `bd9f611`, `5395a89`, `18cae74`, `606fc05`, `ffed016` | W12
{now} | W12 | итог с блокером | полная регрессия на новой модели: {len(by)} сценариев, {total[1]} чистых прогонов, {total[0]} пройдены; C01 — {c01[0]} из {c01[1]}; S01 — {s01[0]} из {s01[1]}; покрытие {len(coverage)} ID: {cov_pass} пройдены, {cov_fail} провалены, {cov_none} не измерены; установка — 17 из 17 и два проекта без блокеров | `w12-regression.md`, `w12-coverage.json`, `w12-install/` | W13
{now} | W13 | итог с блокером | сравнение производительности, итоговый отчёт, доказательства; приёмка не пройдена, тег не поставлен | коммит `{head}` и следующий за ним; `w7-07-report.md`, `w12-05-comparison.md` | —
'''
text = text.rstrip("\n") + "\n" + journal
plan.write_text(text, encoding="utf-8")
print("план обновлён")
print(json.dumps({"c01": c01, "s01": s01, "s01_groups": s01_groups, "s01_all": s01_all, "c01_kinds": c01_kinds,
                  "pm": pm, "a": a, "at": at, "sdd": sdd, "reverse": reverse, "total": total,
                  "coverage": [cov_pass, cov_fail, cov_none], "rerun_ids": rerun_ids, "text_only": text_only,
                  "infra": [(name, item["id"], item["run"]) for name, item in infra_items]}, ensure_ascii=False))
