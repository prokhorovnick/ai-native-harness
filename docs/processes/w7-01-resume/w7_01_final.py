#!/usr/bin/env python3
"""Сводка W7.01 по измеренной конфигурации описаний и прогонам до третьего раунда.

Измеренная конфигурация: наборы третьего раунда (2 прогона, таймаут 180 с); наборы, чьи описания не менялись,
берутся из прежнего прогона (в прогоне виден только проверяемый скилл, поэтому его результат от описаний соседей не зависит).
Наборы четвёртого раунда (если каталог есть) заменяют третий раунд для своих скиллов.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, "/data/projects/ai-native-harness/tests")
from run_trigger_evals import is_infra

CHANGED = Path("/tmp/opencode/runs/w7-triggers-final-changed/sets")
R4 = Path("/tmp/opencode/runs/w7-triggers-final-r4/sets")
UNCHANGED = Path("/tmp/opencode/runs/w7-triggers-final-unchanged/sets")
PRE = Path("/tmp/opencode/runs/w7-triggers-final-pre-edit/sets")


def load(*directories: Path) -> dict:
    out = {}
    for directory in directories:
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            out[path.stem] = {row["query"]: row for row in data["rows"]}
    return out


def verdict(runs, should):
    clean = [run for run in runs if not is_infra(run.get("error"))]
    if not clean:
        return "не измерено", 0, 0, len(runs) - len(clean)
    hits = sum(1 for run in clean if run["triggered"])
    ok = (hits / len(clean) >= 0.5) == should
    return ("пройден" if ok else "провален"), hits, len(clean), len(runs) - len(clean)


mid, pre = load(CHANGED), load(PRE)
r4, unchanged = load(R4), load(UNCHANGED)
final = {**mid, **r4, **unchanged}
source = {skill: "итоговый прогон" for skill in {**mid, **r4, **unchanged}}
for skill, rows in pre.items():
    if skill not in final:
        final[skill] = rows
        source[skill] = "прежний прогон"
measured = [skill for skill in final if source[skill] == "итоговый прогон"]
totals = {"sets": 0, "queries": 0, "pos": 0, "neg": 0, "runs": 0, "clean_runs": 0, "failed": 0, "unstable": 0,
          "unmeasured": 0, "infra": 0, "clean_sets": 0, "round4_sets": len(r4),
          "mid_failed": 0, "mid_unmeasured": 0, "pre_failed": 0, "pre_unmeasured": 0}
rows, failures, unstable, unmeasured_list, mid_failures, pre_failures = [], [], [], [], [], []
for skill in sorted(final):
    queries = final[skill]
    pos = sum(1 for row in queries.values() if row["should_trigger"])
    failed = unstable_count = unmeasured = infra = runs_total = clean_total = 0
    mid_failed = mid_unmeasured = pre_failed = pre_unmeasured = 0
    for query, row in queries.items():
        state, hits, clean, bad = verdict(row["runs"], row["should_trigger"])
        runs_total += len(row["runs"]); clean_total += clean; infra += bad
        mark = "да" if row["should_trigger"] else "нет"
        if state == "не измерено":
            unmeasured += 1
            unmeasured_list.append((skill, mark, query))
        elif state == "провален":
            failed += 1
            failures.append((skill, mark, f"{hits}/{clean}", query))
        elif clean > 1 and 0 < hits < clean:
            unstable_count += 1
            unstable.append((skill, mark, f"{hits}/{clean}", query))
        for other, bucket, counter in ((mid, mid_failures, "mid"), (pre, pre_failures, "pre")):
            runs = other.get(skill, {}).get(query, {}).get("runs", [])
            if not runs:
                continue
            other_state, other_hits, other_clean, _ = verdict(runs, row["should_trigger"])
            if other_state == "провален":
                bucket.append((skill, mark, f"{other_hits}/{other_clean}", query))
                if counter == "mid":
                    mid_failed += 1
                else:
                    pre_failed += 1
            elif other_state == "не измерено":
                if counter == "mid":
                    mid_unmeasured += 1
                else:
                    pre_unmeasured += 1
    totals["sets"] += 1; totals["queries"] += len(queries); totals["pos"] += pos; totals["neg"] += len(queries) - pos
    totals["failed"] += failed; totals["unstable"] += unstable_count; totals["unmeasured"] += unmeasured
    totals["infra"] += infra; totals["runs"] += runs_total; totals["clean_runs"] += clean_total
    totals["mid_failed"] += mid_failed; totals["mid_unmeasured"] += mid_unmeasured
    totals["pre_failed"] += pre_failed; totals["pre_unmeasured"] += pre_unmeasured
    if not failed and not unmeasured:
        totals["clean_sets"] += 1
    rows.append((skill, source[skill], len(queries), pos, len(queries) - pos, clean_total, failed, unstable_count, unmeasured, infra,
                 mid_failed if skill in mid else "", pre_failed if skill in mid else ""))

totals["passed"] = totals["queries"] - totals["failed"] - totals["unmeasured"]
totals["share_passed"] = round(totals["passed"] / totals["queries"], 4) if totals["queries"] else None
totals["measured_sets"] = len(measured)
totals["measured_failed"] = sum(row[6] for row in rows if row[1] == "итоговый прогон")
totals["measured_unmeasured"] = sum(row[8] for row in rows if row[1] == "итоговый прогон")
lines = ["| Скилл | Источник | Запросов | Положительных | Отрицательных | Чистых прогонов | Провалено | Нестабильных | Без чистого прогона | Инфра-сбоев | Провалено после 3-го раунда | Провалено до 3-го раунда |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|"]
for row in rows:
    lines.append("| `" + row[0] + "` | " + row[1] + " | " + " | ".join(str(x) for x in row[2:]) + " |")
table = "\n".join(lines)
print(json.dumps(totals, ensure_ascii=False))
print(table)
for title, items in (("провалы на измеренной конфигурации", failures), ("нестабильные", unstable),
                     ("без чистого прогона", unmeasured_list), ("провалы после третьего раунда", mid_failures),
                     ("провалы до правок", pre_failures)):
    print(f"--- {title}")
    for item in items:
        print("  " + ": ".join(str(part) for part in item))
Path("/tmp/opencode/w7/w7-01-final.json").write_text(json.dumps(
    {"totals": totals, "rows": rows, "source": source, "failures": failures, "unstable": unstable,
     "unmeasured": unmeasured_list, "mid_failures": mid_failures, "pre_failures": pre_failures},
    ensure_ascii=False, indent=1), encoding="utf-8")
Path("/tmp/opencode/w7/w7-01-tables.md").write_text(table + "\n", encoding="utf-8")
