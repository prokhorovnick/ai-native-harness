#!/usr/bin/env python3
"""Довести число чистых прогонов до двух в наборах модели minimax/MiniMax-M3.1-Flash.

Запросы, у которых часть прогонов ушла в инфраструктурный сбой, получают недостающие прогоны.
Наборы из каталога границ (r4) заменяют наборы первого прогона для своих скиллов.
HARNESS_RUN_ROOT — общий каталог сессии-владельца: набор готовится в нём, прогоны идут без отдельных каталогов.
"""
import json
import os
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path("/data/projects/ai-native-harness")
sys.path.insert(0, str(ROOT / "tests"))
import run_trigger_evals as evals  # noqa: E402

BASE = Path(os.environ.get("HARNESS_TOPUP_BASE", "/tmp/opencode/runs/w7-triggers-m31-nested"))
R4 = Path(os.environ.get("HARNESS_TOPUP_R4", "/tmp/opencode/runs/w7-triggers-m31-nested-r4"))
RUN_ROOT = Path(os.environ["HARNESS_RUN_ROOT"]) if os.environ.get("HARNESS_RUN_ROOT") else None
MODEL = "minimax/MiniMax-M3.1-Flash"
WANT = 2
JOBS = 16


def clean_runs(row: dict) -> list:
    return [run for run in row["runs"] if not evals.is_infra(run.get("error"))]


# Наборы итоговой конфигурации (R4) заменяют наборы первого прогона: добор идёт только по ним.
r4_skills = {path.stem for path in (R4 / "sets").glob("*.json")} if (R4 / "sets").is_dir() else set()
sources = [R4 / "sets"] if r4_skills else [BASE / "sets"]
groups: dict[Path, list] = defaultdict(list)
for path in sorted(path for directory in sources for path in directory.glob("*.json")):
    if path.stem in r4_skills and path.parent != R4 / "sets":
        continue  # набор заменён прогонами после правки границ
    data = json.loads(path.read_text(encoding="utf-8"))
    skill = evals.skill_path(path.stem)
    if skill is None:
        continue
    name, description, _ = evals.parse_skill_md(skill)
    for row in data["rows"]:
        for _ in range(max(0, WANT - len(clean_runs(row)))):
            groups[path].append((skill, name, description, row["query"]))

total = sum(len(jobs) for jobs in groups.values())
print(f"дополнительных прогонов: {total}", flush=True)
for path, jobs in groups.items():
    if RUN_ROOT is not None:
        evals.prepare_root(RUN_ROOT, sorted(item.parent for item in (ROOT / "skills").rglob("SKILL.md")))
        workdir, prepare = RUN_ROOT, False
    else:
        workdir = Path("/tmp/opencode/runs/w7-topup-work")
        workdir.mkdir(parents=True, exist_ok=True)
        prepare = True

    def work(job):
        skill, name, description, query = job
        return evals.run_query(query, name, skill, description, 180, MODEL, workdir, 2, True, prepare, "skill-only", 1)

    with ThreadPoolExecutor(max_workers=JOBS) as pool:
        outcomes = list(pool.map(work, jobs))
    data = json.loads(path.read_text(encoding="utf-8"))
    by_query: dict[str, list] = defaultdict(list)
    for (_, _, _, query), outcome in zip(jobs, outcomes):
        by_query[query].append(outcome)
    for row in data["rows"]:
        row["runs"] += by_query.get(row["query"], [])
    evals.write_json(path, data)
    summary = evals.evaluate(data, 0.5)["summary"]
    print(f"{path.stem}: {summary['status']}; запросов {summary['queries']}, провалено {summary['failed']}, "
          f"не измерено {summary['unmeasured']}, инфра-сбоев {summary['infra']}", flush=True)
left = 0
for path in sorted(path for directory in sources for path in directory.glob("*.json")):
    if path.stem in r4_skills and path.parent != R4 / "sets":
        continue
    data = json.loads(path.read_text(encoding="utf-8"))
    left += sum(1 for row in data["rows"] if len(clean_runs(row)) < WANT)
print(f"запросов с числом чистых прогонов меньше {WANT}: {left}", flush=True)
