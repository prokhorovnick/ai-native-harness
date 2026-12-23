#!/usr/bin/env python3
"""Диагностика ложных срабатываний триггеров: запрос при всех скиллах сразу.

Обычный прогон (`tests/run_trigger_evals.py`) кладёт в каталог только проверяемый
скилл. Если модель всё равно берёт его на чужом запросе, нужно понять, виновато
ли описание скилла или сам метод. Здесь тот же запрос прогоняется со всеми
скиллами дерева: видно, какой скилл выбирает модель, когда есть выбор.

Запуск:
    python3 tests/trigger_diag.py --queries docs/processes/triggers/diag-queries.json \
        --out docs/processes/triggers/all-skills-diagnostic.json [--model zai/glm-4.5-air]
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "skills" / "methodologist" / "methodologist-skill-creator" / "scripts"))
import oc_client  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--queries", type=Path, required=True, help="JSON: [{query, tested, expected}]")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--model", default=None)
    parser.add_argument("--timeout", type=float, default=180.0)
    parser.add_argument("--workdir", type=Path, default=Path("/tmp/opencode/trigger-diag"))
    args = parser.parse_args()

    skills = sorted(path.parent for path in (ROOT / "skills").rglob("SKILL.md")
                    if not any(part.startswith(".") for part in path.parts))
    items = json.loads(args.queries.read_text(encoding="utf-8"))
    args.workdir.mkdir(parents=True, exist_ok=True)
    rows: list[dict] = []
    for item in items:
        workdir = args.workdir / uuid.uuid4().hex
        row = {"query": item["query"], "tested": item.get("tested"), "expected": item.get("expected")}
        try:
            oc_client.prepare_workdir(workdir, skills)
            result = oc_client.run(item["query"], workdir, model=args.model, agent="build", timeout=args.timeout,
                                   permissions="read-only", stop_on_tool=["skill"])
            row["skills_used"] = result.get("skills_used", [])
            row["error"] = result.get("error")
        except Exception as error:  # noqa: BLE001 — сбой связи не должен ронять диагностику
            row["skills_used"] = []
            row["error"] = f"{type(error).__name__}: {error}"
        finally:
            shutil.rmtree(workdir, ignore_errors=True)
        tested = row.get("tested")
        row["tested_loaded"] = bool(tested) and tested in row["skills_used"]
        row["expected_loaded"] = bool(row.get("expected")) and row["expected"] in row["skills_used"]
        rows.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"model": args.model, "skills": len(skills), "rows": rows}, ensure_ascii=False, indent=2)
                        + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
