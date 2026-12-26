#!/usr/bin/env python3
"""Сводный отчёт сценариев для прогона покрытия.

Для каждого ID берутся прогоны из первого по приоритету источника, где есть хотя бы один чистый прогон.
Прогоны PM-сценариев на дереве до уточнения pm-process не учитываются (кроме S02/S03).
"""
import json
from pathlib import Path

HARNESS = Path("/data/projects/ai-native-harness")
PM_ROLE = {json.loads(p.read_text(encoding="utf-8"))["id"]: json.loads(p.read_text(encoding="utf-8"))["role"]
           for p in (HARNESS / "tests" / "scenarios").glob("*.json")}
PRE_FIX_OK = {"S02-skill-denied", "S03-skill-allowed"}  # не зависят от правила продолжения работы

# (отчёт, дерево после уточнения pm-process); порядок — приоритет
SOURCES = [
    ("/tmp/opencode/runs/w7-02-pm-m31/report.json", True),
    ("/tmp/opencode/runs/w7-02-c01-m31/report.json", True),
    ("/tmp/opencode/runs/w7-02-pm-rerun2/report.json", True),
    ("/tmp/opencode/runs/w7-02-c01-rerun2/report.json", True),
    ("/tmp/opencode/runs/w7-02-s01/report.json", True),
    ("/tmp/opencode/runs/w7-05-baseline-final/report.json", True),
    ("/tmp/opencode/runs/w7-02-pm-regression/report.json", True),
    ("/tmp/opencode/runs/w7-02-c01/report.json", True),
    ("/tmp/opencode/runs/w7-02-critical/report.json", False),
    ("/tmp/opencode/runs/w7-05-baseline/report.json", False),
    ("/tmp/opencode/runs/w7-02-scenarios-rerun3/report.json", False),
    ("/tmp/opencode/runs/w7-02-scenarios-rerun2/report.json", False),
    ("/tmp/opencode/runs/w7-02-scenarios-rerun/report.json", False),
    ("/tmp/opencode/runs/w7-02-scenarios/report.json", False),
]

chosen: dict[str, tuple[str, list[dict]]] = {}
for path, post in SOURCES:
    p = Path(path)
    if not p.is_file():
        continue
    by_id: dict[str, list[dict]] = {}
    for item in json.loads(p.read_text(encoding="utf-8"))["results"]:
        sid = item["id"]
        if PM_ROLE.get(sid) == "pm" and sid not in PRE_FIX_OK and not post:
            continue
        by_id.setdefault(sid, []).append(item)
    for sid, runs in by_id.items():
        if sid in chosen or not any(not run.get("infra") for run in runs):
            continue
        chosen[sid] = (p.parent.name, runs)

results, sources = [], {}
for sid in sorted(chosen):
    name, runs = chosen[sid]
    results += runs
    sources[sid] = [name]
out = Path("/tmp/opencode/runs/w7-02-merged")
out.mkdir(parents=True, exist_ok=True)
(out / "report.json").write_text(json.dumps({"results": results, "sources": sources}, ensure_ascii=False, indent=1), encoding="utf-8")
clean = [r for r in results if not r.get("infra")]
print("сценариев:", len(chosen), "| чистых прогонов:", len(clean), "| инфра-сбоев:", len(results) - len(clean))
print("пройдены не полностью:", sorted({r["id"] for r in clean if not r["passed"]}))
