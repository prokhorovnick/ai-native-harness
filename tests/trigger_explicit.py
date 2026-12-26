#!/usr/bin/env python3
"""Сравнение явного применения скилла и самостоятельного выбора.

Один и тот же запрос прогоняется со всеми скиллами дерева в двух условиях:

  A. самостоятельный выбор — запрос без указания скилла;
  B. явное применение — к запросу добавлено «Используй скилл <id>.».

Сравниваются доли загрузки ожидаемого скилла. Явное применение — отдельное условие:
его доля не является показателем качества самостоятельного выбора.

Запуск:
    python3 tests/trigger_explicit.py --out docs/processes/triggers/w7-01-explicit-vs-autonomous.json \
        [--model zai/glm-5.3-flash] [--jobs 4] [--timeout 90]
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import time
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "skills" / "methodologist" / "methodologist-skill-creator" / "scripts"))

import oc_client  # noqa: E402


def positive_query(skill_id: str) -> str | None:
    path = ROOT / "tests" / "skills" / skill_id / "trigger-set.json"
    if not path.is_file():
        return None
    for row in json.loads(path.read_text(encoding="utf-8")):
        if row.get("should_trigger"):
            return row["query"]
    return None


def run_condition(query: str, skills: list[Path], model: str | None, timeout: float, workdir: Path,
                  prepare: bool = True) -> dict:
    directory = workdir / uuid.uuid4().hex if prepare else workdir
    try:
        if prepare:
            oc_client.prepare_workdir(directory, skills)
        result = oc_client.run(query, directory, model=model, agent="build", timeout=timeout,
                               permissions="skill-only", stop_on_tool=["skill"], prepare=prepare, stop_after_skills=1)
        return {"skills_used": result.get("skills_used", []), "error": result.get("error")}
    except Exception as error:  # noqa: BLE001 — сбой связи не должен ронять сравнение
        return {"skills_used": [], "error": f"{type(error).__name__}: {error}"}
    finally:
        if prepare:
            shutil.rmtree(directory, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--model", default=None)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--timeout", type=float, default=90.0)
    parser.add_argument("--workdir", type=Path, default=Path("/tmp/opencode/trigger-explicit"))
    args = parser.parse_args()

    skills = sorted(path.parent for path in (ROOT / "skills").rglob("SKILL.md")
                    if not any(part.startswith(".") for part in path.parts))
    tree = json.loads((ROOT / "skills" / "tree.json").read_text(encoding="utf-8"))
    active = [item["id"] for item in tree["skills"] if item.get("status") == "active"]
    items = [(skill_id, positive_query(skill_id)) for skill_id in active]
    items = [(skill_id, query) for skill_id, query in items if query]
    args.workdir.mkdir(parents=True, exist_ok=True)
    # HARNESS_RUN_ROOT — общий каталог сессии-владельца: все скиллы готовятся в нём один раз.
    root = os.environ.get("HARNESS_RUN_ROOT")
    prepare = not root
    if root:
        args.workdir = Path(root)
        oc_client.prepare_workdir(args.workdir, skills)
        time.sleep(2.0)

    def one(item: tuple[str, str]) -> dict:
        skill_id, query = item
        autonomous = run_condition(query, skills, args.model, args.timeout, args.workdir, prepare)
        explicit = run_condition(f"{query}\n\nИспользуй скилл {skill_id}.", skills, args.model, args.timeout, args.workdir, prepare)
        row = {"skill": skill_id, "query": query, "autonomous": autonomous["skills_used"],
               "explicit": explicit["skills_used"], "autonomous_error": autonomous["error"], "explicit_error": explicit["error"]}
        print(json.dumps(row, ensure_ascii=False), flush=True)
        return row

    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        rows = list(pool.map(one, items))

    measured = [row for row in rows if not row["autonomous_error"] and not row["explicit_error"]]
    total = len(measured) or 1
    summary = {
        "queries": len(rows),
        "measured": len(measured),
        "autonomous_expected": round(sum(1 for row in measured if row["skill"] in row["autonomous"]) / total, 3),
        "autonomous_other_only": round(sum(1 for row in measured if row["autonomous"] and row["skill"] not in row["autonomous"]) / total, 3),
        "autonomous_none": round(sum(1 for row in measured if not row["autonomous"]) / total, 3),
        "explicit_expected": round(sum(1 for row in measured if row["skill"] in row["explicit"]) / total, 3),
        "explicit_extra_skills": round(sum(1 for row in measured if len([s for s in row["explicit"] if s != row["skill"]]) > 0) / total, 3),
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"model": args.model, "skills": len(skills), "summary": summary, "rows": rows},
                                   ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
