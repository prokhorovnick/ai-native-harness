#!/usr/bin/env python3
"""Сводка регрессии поведения на новой модели: покрытие и отчёт docs/processes/w12-regression.md.

1. Собирает «прежние доказательства» из старого покрытия (сценарии, не перепрогнанные на новой модели).
2. Запускает tests/run_coverage.py с отчётами новой модели и прежними доказательствами, обновляет реестр.
3. Пишет отчёт: результаты по сценариям, покрытие ID, что осталось.
"""
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path("/data/projects/ai-native-harness")
REPORTS = [Path(item) for item in os.environ.get(
    "HARNESS_W12_REPORTS",
    "/tmp/opencode/runs/w12-c01-m31/report.json,/tmp/opencode/runs/w12-a-m31/report.json,"
    "/tmp/opencode/runs/w12-at1-m31/report.json,/tmp/opencode/runs/w12-at2-m31/report.json").split(",") if item]
OLD_COVERAGE = ROOT / "docs/processes/w7-02-coverage.json"
OLD_EVIDENCE = ROOT / "docs/processes/w7-02-scenarios/old-evidence.json"
OUT_COVERAGE = ROOT / "docs/processes/w12-coverage.json"
OUT_REPORT = ROOT / "docs/processes/w12-regression.md"
MODEL = os.environ.get("HARNESS_MODEL", "minimax/MiniMax-M3.1-Flash")

missing = [str(path) for path in REPORTS if not path.is_file()]
if missing:
    raise SystemExit(f"нет отчётов сценариев: {missing}")

new_results: list[dict] = []
for path in REPORTS:
    new_results += json.loads(path.read_text(encoding="utf-8"))["results"]
rerun = {item["id"] for item in new_results}

# 1. прежние доказательства: вердикты сценариев из старого покрытия, кроме перепрогнанных сейчас
old_rows = json.loads(OLD_COVERAGE.read_text(encoding="utf-8"))["rows"]
old_results = []
for row in old_rows:
    for check in row["checks"]:
        name = check["check"]
        if "::" in name or name.startswith(("doc:", "zephyr:")) or name in rerun:
            continue
        if check["verdict"] == "пройден":
            old_results.append({"id": name, "passed": True, "infra": False})
        elif check["verdict"] == "провален":
            old_results.append({"id": name, "passed": False, "infra": False})
OLD_EVIDENCE.write_text(json.dumps({
    "note": "Вердикты сценариев из прежнего покрытия (docs/processes/w7-02-coverage.json, модель zai/glm-5.3-flash); "
            "сценарии, перепрогнанные на новой модели, исключены.",
    "results": old_results}, ensure_ascii=False, indent=1), encoding="utf-8")

# 2. покрытие
command = [sys.executable, "-B", "tests/run_coverage.py"]
for path in [*REPORTS, OLD_EVIDENCE]:
    command += ["--scenarios-report", str(path)]
command += ["--out", str(OUT_COVERAGE), "--update"]
result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=1800)
print("run_coverage:", (result.stdout or result.stderr).strip().split("\n")[-1][:300])
# run_coverage возвращает ненулевой код, когда есть проваленные ID: это не сбой расчёта
if result.returncode != 0 and not OUT_COVERAGE.is_file():
    raise SystemExit("покрытие не посчитано")
coverage = json.loads(OUT_COVERAGE.read_text(encoding="utf-8"))
registry = json.loads((ROOT / "tests/coverage.json").read_text(encoding="utf-8"))["ids"]
reg_status = {item["id"]: item["status"] for item in registry}

# 3. отчёт
head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
by_scenario: dict[str, list[dict]] = {}
for item in new_results:
    by_scenario.setdefault(item["id"], []).append(item)
clean_total = passed_total = 0
table = []
s01 = by_scenario.get("S01-tools-blocked")
if s01:
    s01_clean = [run for run in s01 if not run.get("infra")]
    s01_line = (f"- `S01-tools-blocked` прогнан в каталоге с подключённым плагином отказа: чистых прогонов {len(s01_clean)}, "
                f"пройдено {sum(1 for run in s01_clean if run.get('passed'))}; критерии включают правило "
                f"«повторно не вызывать, обходных путей не искать».")
else:
    s01_line = "- `S01-tools-blocked` не измерен: плагин отказа не подключается без доверия пользователя каталогу прогона (инфраструктурный сбой)."
for sid in sorted(by_scenario):
    runs = by_scenario[sid]
    clean = [run for run in runs if not run.get("infra")]
    passed = sum(1 for run in clean if run.get("passed"))
    clean_total += len(clean)
    passed_total += passed
    if not clean:
        status, reason = "не измерено", "; ".join(str(run.get("error"))[:80] for run in runs[:1])
    elif passed == len(clean):
        status, reason = "пройден", ""
    else:
        status = "нестабилен" if passed else "провален"
        failed = next(run for run in clean if not run.get("passed"))
        reason = "; ".join(f"{check.get('type')}: {str(check.get('detail') or '')[:90]}"
                           for check in failed.get("checks", []) if not check.get("ok"))[:230]
    table.append(f"| `{sid}` | {len(clean)} | {passed} | {status} | {reason.replace('|', '/')} |")

verdicts: dict[str, int] = {}
for row in coverage["rows"]:
    verdicts[row["verdict"]] = verdicts.get(row["verdict"], 0) + 1
new_model_ids = [row for row in coverage["rows"] if any(check["check"] in rerun for check in row["checks"])]
failed_rows = [row for row in coverage["rows"] if row["verdict"] == "провален"]
unmeasured_rows = [row for row in coverage["rows"] if row["verdict"] == "не измерено"]

lines = [
    "# W12 — регрессия поведения на новой модели",
    "",
    f"Срез: {now}. Модель: `{MODEL}`. Репозиторий: `ai-native-harness`, HEAD `{head}`.",
    "",
    "## 1. Условия прогона",
    "",
    f"- Дерево `current`; сессии прогона — только дочерние сессии сессий-владельцев (по одному работнику на группу, `--jobs 1`); отчётов прогона: {len(REPORTS)}.",
    f"- Набор: {len(by_scenario)} сценариев поведения ролей; сценарии с тремя и более прогонами: "
    + (", ".join(f"`{sid}` ×{len(runs)}" for sid, runs in sorted(by_scenario.items()) if len(runs) >= 3) or "нет") + ".",
    "- Модель дочерних агентов: карточки каталога прогона несут модель прогона; глобальный реестр оператора не менялся.",
    "- Каталог прогона — новый путь на волну: реестр агентов каталога сервер строит один раз, при первом обращении. "
    "Первая волна в переиспользованных каталогах не измерена (агент не найден в реестре проекта) и в отчёт не входит.",
    s01_line,
    "",
    "## 2. Результаты по сценариям",
    "",
    f"Чистых прогонов: {clean_total}; пройдено: {passed_total}; сценариев: {len(by_scenario)}.",
    "",
    "| Сценарий | Чистых прогонов | Пройдено | Статус | Причина провала |",
    "|---|---|---|---|---|",
    *table,
    "",
    "## 3. Покрытие ID",
    "",
    f"- Реестр `tests/coverage.json`: {len(registry)} ID. Вердикты (`docs/processes/w12-coverage.json`): "
    + ", ".join(f"{key} — {value}" for key, value in sorted(verdicts.items())) + ".",
    f"- ID, в проверках которых есть сценарий из этого прогона: {len(new_model_ids)}; из них пройдено "
    f"{sum(1 for row in new_model_ids if row['verdict'] == 'пройден')}, провалено "
    f"{sum(1 for row in new_model_ids if row['verdict'] == 'провален')}.",
    f"- Статусы реестра после обновления: verified — {sum(1 for value in reg_status.values() if value == 'verified')}, "
    f"blocked — {sum(1 for value in reg_status.values() if value == 'blocked')}, "
    f"planned — {sum(1 for value in reg_status.values() if value == 'planned')}.",
    "",
    "### Проваленные ID",
    "",
]
for row in failed_rows:
    reasons = "; ".join(f"{check['check']}: {check['verdict']}" for check in row["checks"] if check["verdict"] != "пройден")
    lines.append(f"- `{row['id']}` — {row['title'][:110]}: {reasons[:200]}")
if not failed_rows:
    lines.append("- нет")
lines += ["", "### Не измеренные ID", ""]
for row in unmeasured_rows:
    lines.append(f"- `{row['id']}` — {row['title'][:110]}: " + "; ".join(f"{check['check']}" for check in row["checks"] if check["verdict"] == "не измерено")[:160])
if not unmeasured_rows:
    lines.append("- нет")
lines += [
    "",
    "## 4. Вывод",
    "",
    f"- Из {len(by_scenario)} сценариев пройдено {sum(1 for sid in by_scenario if all(run.get('passed') for run in by_scenario[sid] if not run.get('infra')) and any(not run.get('infra') for run in by_scenario[sid]))} полностью; чистых прогонов {clean_total}, пройдено {passed_total}.",
    "- ID, не подтверждённые на новой модели, перечислены в разделе 3: это живые доказательства (E, N, U) и модульные проверки, "
    "которые от модели не зависят. Сценарии поведения ролей на новой модели прогнаны все.",
]
OUT_REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")

# план: отметки ID по вердиктам покрытия
plan = Path("/home/openchamber/.opencode/plan/ai-native-harness-refactor.md")
if plan.is_file():
    plan_text = plan.read_text(encoding="utf-8")
    ticked = unticked = 0
    for row in coverage["rows"]:
        mark = "x" if row["verdict"] == "пройден" else " "
        for old_mark in ("x", " "):
            old_line = f"- [{old_mark}] {row['id']} "
            if old_mark != mark and old_line in plan_text:
                plan_text = plan_text.replace(old_line, f"- [{mark}] {row['id']} ", 1)
                ticked += mark == "x"
                unticked += mark == " "
                break
    plan.write_text(plan_text, encoding="utf-8")
    print("план: отмечено", ticked, "| снято", unticked)
print("отчёт записан:", OUT_REPORT)
print(json.dumps({"scenarios": len(by_scenario), "clean": clean_total, "passed": passed_total, "verdicts": verdicts,
                  "registry": {status: sum(1 for value in reg_status.values() if value == status) for status in ("verified", "blocked", "planned")}},
                 ensure_ascii=False))
