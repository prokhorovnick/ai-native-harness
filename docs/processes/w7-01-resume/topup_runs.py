#!/usr/bin/env python3
"""Довести число чистых прогонов до двух в изменённых наборах итоговой конфигурации.

Запросы, у которых часть прогонов ушла в инфраструктурный сбой, получают недостающие прогоны.
"""
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path("/data/projects/ai-native-harness")
sys.path.insert(0, str(ROOT / "tests"))
import run_trigger_evals as evals  # noqa: E402

DIRS = [Path("/tmp/opencode/runs/w7-triggers-final-changed"), Path("/tmp/opencode/runs/w7-triggers-final-r4")]
DIRS = [directory for directory in DIRS if (directory / "sets").is_dir()]
MODEL = "zai/glm-5.3-flash"
WANT = 2
JOBS = 10


def clean_runs(row: dict) -> list:
    return [run for run in row["runs"] if not evals.is_infra(run.get("error"))]


R4 = Path("/tmp/opencode/runs/w7-triggers-final-r4/sets")
r4_skills = {path.stem for path in R4.glob("*.json")} if R4.is_dir() else set()

jobs = []
for path in sorted(path for directory in DIRS for path in (directory / "sets").glob("*.json")):
    if path.stem in r4_skills and path.parent != R4:
        continue  # набор заменён четвёртым раундом
    data = json.loads(path.read_text(encoding="utf-8"))
    skill = evals.skill_path(path.stem)
    if skill is None:
        continue
    name, description, _ = evals.parse_skill_md(skill)
    for row in data["rows"]:
        for _ in range(max(0, WANT - len(clean_runs(row)))):
            jobs.append((path, skill, name, description, row["query"]))

print(f"дополнительных прогонов: {len(jobs)}", flush=True)
if jobs:
    workdir = Path("/tmp/opencode/runs/w7-topup-work")
    workdir.mkdir(parents=True, exist_ok=True)

    def work(job):
        _, skill, name, description, query = job
        return evals.run_query(query, name, skill, description, 180, MODEL, workdir, 2)

    with ThreadPoolExecutor(max_workers=JOBS) as pool:
        outcomes = list(pool.map(work, jobs))
    by_path: dict[Path, dict[str, list]] = {}
    for (path, _, _, _, query), outcome in zip(jobs, outcomes):
        by_path.setdefault(path, {}).setdefault(query, []).append(outcome)
    for path, queries in by_path.items():
        data = json.loads(path.read_text(encoding="utf-8"))
        for row in data["rows"]:
            row["runs"] += queries.get(row["query"], [])
        evals.write_json(path, data)
        summary = evals.evaluate(data, 0.5)["summary"]
        print(f"{path.stem}: {summary['status']}; запросов {summary['queries']}, провалено {summary['failed']}, "
              f"не измерено {summary['unmeasured']}, инфра-сбоев {summary['infra']}", flush=True)
left = 0
for path in sorted(path for directory in DIRS for path in (directory / "sets").glob("*.json")):
    if path.stem in r4_skills and path.parent != R4:
        continue
    data = json.loads(path.read_text(encoding="utf-8"))
    left += sum(1 for row in data["rows"] if len(clean_runs(row)) < WANT)
print(f"запросов с числом чистых прогонов меньше {WANT}: {left}", flush=True)
