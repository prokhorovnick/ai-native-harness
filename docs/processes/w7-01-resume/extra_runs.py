#!/usr/bin/env python3
"""Довести строки с провалом или нестабильным вердиктом до заданного числа чистых прогонов.

Использование: HARNESS_RUN_ROOT=<каталог владельца> HARNESS_RUN_PARENT_ID=<id> \
    python3 extra_runs.py <каталог результатов> [число чистых прогонов, по умолчанию 6]

Порог правила не меняется: вердикт строки — доля первого выбора ≥ 0,5 для положительного запроса
и < 0,5 для отрицательного. Дополнительные прогоны только снижают шум двух прогонов.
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

OUT = Path(sys.argv[1])
WANT = int(sys.argv[2]) if len(sys.argv) > 2 else 6
MODEL = os.environ.get("HARNESS_MODEL", "minimax/MiniMax-M3.1-Flash")
RUN_ROOT = Path(os.environ["HARNESS_RUN_ROOT"])
JOBS = 16


def clean(row: dict) -> list:
    return [run for run in row["runs"] if not evals.is_infra(run.get("error"))]


def needs(row: dict, skill: str) -> bool:
    runs = clean(row)
    if not runs:
        return True
    first = sum(1 for run in runs if (run.get("skills_used") or [None])[0] == skill)
    passed = (first / len(runs) >= 0.5) == row["should_trigger"]
    return (not passed) or (0 < first < len(runs))


groups: dict[Path, list] = defaultdict(list)
for path in sorted((OUT / "sets").glob("*.json")):
    skill = evals.skill_path(path.stem)
    if skill is None:
        continue
    name, description, _ = evals.parse_skill_md(skill)
    data = json.loads(path.read_text(encoding="utf-8"))
    for row in data["rows"]:
        if needs(row, path.stem):
            for _ in range(max(0, WANT - len(clean(row)))):
                groups[path].append((skill, name, description, row["query"]))

total = sum(len(jobs) for jobs in groups.values())
print(f"дополнительных прогонов: {total}", flush=True)
for path, jobs in groups.items():
    evals.prepare_root(RUN_ROOT, sorted(item.parent for item in (ROOT / "skills").rglob("SKILL.md")))

    def work(job):
        skill, name, description, query = job
        return evals.run_query(query, name, skill, description, 180, MODEL, RUN_ROOT, 2, True, False, "skill-only", 1)

    with ThreadPoolExecutor(max_workers=JOBS) as pool:
        outcomes = list(pool.map(work, jobs))
    data = json.loads(path.read_text(encoding="utf-8"))
    by_query: dict[str, list] = defaultdict(list)
    for (_, _, _, query), outcome in zip(jobs, outcomes):
        by_query[query].append(outcome)
    for row in data["rows"]:
        row["runs"] += by_query.get(row["query"], [])
    evals.write_json(path, data)
    print(f"{path.stem}: дополнено прогонов {len(jobs)}", flush=True)
print("готово", flush=True)
