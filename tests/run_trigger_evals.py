#!/usr/bin/env python3
"""Общий прогон триггерных наборов скиллов: `tests/skills/<id>/trigger-set.json`.

Для каждого зарегистрированного набора запросы прогоняются через сервер OpenCode
так же, как в `run_eval.py` скилла `methodologist-skill-creator`: в отдельном
каталоге лежит копия только проверяемого скилла; сработал — модель вызвала
инструмент `skill` с этим скиллом.

Инфраструктурные сбои (лимит провайдера, таймаут, обрыв соединения) отделяются
от провалов по существу: такой прогон не засчитывается и повторяется. Запрос,
у которого не осталось чистых прогонов, считается неизмеренным.

Использование:
    python3 tests/run_trigger_evals.py --model zai/glm-4.5-air \
        --out /tmp/opencode/runs/triggers [--jobs 1] [--runs 2] [--only infra-]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "skills" / "methodologist" / "methodologist-skill-creator" / "scripts"))

import run_eval  # noqa: E402
from utils import parse_skill_md  # noqa: E402

INFRA_MARKERS = (
    "rate limit", "rate-limit", "quota", "timeout", "connection reset", "сервер недоступен",
    "http 5", "http 4", "agent not found", "skill not found", "session not found",
)


def is_infra(error: object) -> bool:
    text = (json.dumps(error, ensure_ascii=False) if isinstance(error, dict) else str(error or "")).lower()
    return any(marker in text for marker in INFRA_MARKERS)


def skill_path(skill_id: str) -> Path | None:
    matches = sorted(path.parent for path in (ROOT / "skills").rglob("SKILL.md") if path.parent.name == skill_id)
    return matches[0] if matches else None


def run_query(query: str, name: str, path: Path, description: str, timeout: float, model: str | None,
              workdir: Path, retries: int) -> dict:
    """Один прогон запроса; инфраструктурный сбой повторяется."""
    outcome: dict = {}
    for attempt in range(retries + 1):
        outcome = run_eval.run_single_query(query, name, path, description, timeout, model, "build", workdir)
        if not is_infra(outcome.get("error")):
            break
        time.sleep(15 + 15 * attempt)
    return outcome


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", default=None)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--runs", type=int, default=2, help="прогонов на запрос")
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--threshold", type=float, default=0.5)
    parser.add_argument("--retries", type=int, default=1, help="повторов при инфраструктурном сбое")
    parser.add_argument("--only", default=None, help="префиксы идентификаторов через запятую")
    args = parser.parse_args()

    sets = sorted((ROOT / "tests" / "skills").glob("*/trigger-set.json"))
    if args.only:
        prefixes = tuple(item.strip() for item in args.only.split(",") if item.strip())
        sets = [path for path in sets if path.parent.name.startswith(prefixes)]
    args.out.mkdir(parents=True, exist_ok=True)
    workdir = args.out / "work"
    workdir.mkdir(exist_ok=True)

    table: list[dict] = []
    details: dict[str, list[dict]] = {}
    started = time.time()
    for set_path in sets:
        skill_id = set_path.parent.name
        path = skill_path(skill_id)
        if path is None:
            table.append({"id": skill_id, "queries": 0, "passed": 0, "failed": 0, "unmeasured": 0, "infra": 0,
                          "status": "нет скилла"})
            continue
        name, description, _ = parse_skill_md(path)
        queries = json.loads(set_path.read_text(encoding="utf-8"))
        jobs = [(item["query"], bool(item["should_trigger"])) for item in queries for _ in range(args.runs)]
        with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
            outcomes = list(pool.map(lambda job: run_query(job[0], name, path, description, args.timeout, args.model,
                                                           workdir, args.retries), jobs))
        grouped: dict[str, list[dict]] = {}
        should: dict[str, bool] = {}
        for (query, flag), outcome in zip(jobs, outcomes):
            grouped.setdefault(query, []).append(outcome)
            should[query] = flag
        rows: list[dict] = []
        infra = 0
        for query, runs in grouped.items():
            clean = [run for run in runs if not is_infra(run.get("error"))]
            infra += len(runs) - len(clean)
            if not clean:
                rows.append({"query": query, "should_trigger": should[query], "status": "не измерено",
                             "rate": None, "runs": 0})
                continue
            rate = sum(1 for run in clean if run["triggered"]) / len(clean)
            passed = rate >= args.threshold if should[query] else rate < args.threshold
            rows.append({"query": query, "should_trigger": should[query], "status": "пройден" if passed else "провален",
                         "rate": round(rate, 3), "runs": len(clean)})
        details[skill_id] = rows
        failed = sum(1 for row in rows if row["status"] == "провален")
        unmeasured = sum(1 for row in rows if row["status"] == "не измерено")
        status = "пройден" if not failed and not unmeasured else ("не измерено" if not failed else "провален")
        table.append({"id": skill_id, "queries": len(rows), "passed": len(rows) - failed - unmeasured,
                      "failed": failed, "unmeasured": unmeasured, "infra": infra, "status": status})
        print(f"{skill_id}: {status}; запросов {len(rows)}, провалено {failed}, не измерено {unmeasured}, инфра-сбоев {infra}",
              flush=True)

    summary = {
        "model": args.model, "jobs": args.jobs, "runs_per_query": args.runs,
        "sets": len(table), "queries": sum(row["queries"] for row in table),
        "runs": sum(row["queries"] for row in table) * args.runs,
        "failed": sum(row["failed"] for row in table), "unmeasured": sum(row["unmeasured"] for row in table),
        "infra_failures": sum(row["infra"] for row in table),
        "duration_seconds": round(time.time() - started, 1),
        "table": table, "details": details,
    }
    (args.out / "report.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# Триггерные наборы скиллов", "",
             f"Модель: {args.model or 'модель сессии'}; наборов: {summary['sets']}; запросов: {summary['queries']}; "
             f"прогонов: {summary['runs']}; провалено: {summary['failed']}; не измерено: {summary['unmeasured']}; "
             f"инфра-сбоев: {summary['infra_failures']}", "",
             "| Скилл | Запросов | Пройдено | Провалено | Не измерено | Инфра-сбоев | Статус |", "|---|---|---|---|---|---|---|"]
    for row in table:
        lines.append(f"| {row['id']} | {row['queries']} | {row['passed']} | {row['failed']} | {row['unmeasured']} | {row['infra']} | {row['status']} |")
    failed_rows = [(skill, row) for skill, rows in details.items() for row in rows if row["status"] != "пройден"]
    if failed_rows:
        lines += ["", "## Запросы не пройдены или не измерены", ""]
        lines += [f"- {skill}: «{row['query']}» — {row['status']}, доля срабатываний {row['rate']}, чистых прогонов {row['runs']}"
                  for skill, row in failed_rows]
    (args.out / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0 if summary["failed"] == 0 and summary["unmeasured"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
