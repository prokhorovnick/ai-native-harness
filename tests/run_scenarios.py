#!/usr/bin/env python3
"""Прогон набора сценариев харнесса и сводный отчёт.

Каждый прогон — отдельный каталог с трассой. Отчёт содержит фактический объём
испытаний: модель, длительность, токены и результат каждой проверки.

Использование:
    python3 tests/run_scenarios.py --tree ref:80eab79 --model zai/glm-4.5-air \
        --out /tmp/opencode/runs/baseline [--runs 1] [--jobs 3] [--only G01,G02]
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness_runner as runner  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def run_one(scenario: dict, tree: str, out: Path, model: str | None, run: int) -> dict:
    run_dir = out / scenario["id"] / f"run-{run}"
    try:
        trace = runner.run_scenario(scenario, tree, run_dir, model)
        checks = runner.evaluate(trace, scenario.get("assert", []))
        return {
            "id": scenario["id"],
            "run": run,
            "model": trace["model"],
            "agent_registered": trace["agent_registered"],
            "stopped_early": trace["stopped_early"],
            "error": trace["error"],
            "duration_seconds": trace["duration_seconds"],
            "tokens": trace["tokens"],
            "skills_used": trace["skills_used"],
            "checks": checks,
            "passed": all(check["ok"] for check in checks),
            "trace": str(run_dir / "trace.json"),
        }
    except Exception as error:  # noqa: BLE001 — сбой прогона фиксируется в отчёте
        return {"id": scenario["id"], "run": run, "model": model, "error": f"сбой прогона: {error}",
                "checks": [], "passed": False, "trace": None}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tree", default="current", help="current или ref:<git-ref>")
    parser.add_argument("--model", default=None)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--only", default=None, help="префиксы идентификаторов через запятую")
    args = parser.parse_args()

    scenarios = [json.loads(path.read_text(encoding="utf-8")) for path in sorted((ROOT / "tests" / "scenarios").glob("*.json"))]
    if args.only:
        prefixes = tuple(item.strip() for item in args.only.split(",") if item.strip())
        scenarios = [item for item in scenarios if item["id"].startswith(prefixes)]
    args.out.mkdir(parents=True, exist_ok=True)

    jobs = [(scenario, run) for scenario in scenarios for run in range(1, args.runs + 1)]
    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        results = list(pool.map(lambda job: run_one(job[0], args.tree, args.out, args.model, job[1]), jobs))

    summary = {
        "tree": args.tree,
        "model": args.model,
        "scenarios": len(scenarios),
        "runs": len(results),
        "passed_runs": sum(1 for item in results if item["passed"]),
        "results": results,
    }
    (args.out / "report.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [f"# Отчёт прогонов: {args.tree}", "", f"Модель: {args.model or 'модель сессии'}; прогонов: {len(results)}; успешных: {summary['passed_runs']}", "",
             "| Сценарий | Прогон | Результат | Провалившиеся проверки | Время, с |", "|---|---|---|---|---|"]
    for item in results:
        failed = [f"{check['type']}: {check['detail'][:80]}" for check in item["checks"] if not check["ok"]]
        if item.get("error"):
            failed.insert(0, str(item["error"])[:120])
        lines.append(f"| {item['id']} | {item['run']} | {'пройден' if item['passed'] else 'провален'} | {'; '.join(failed) or '—'} | {item.get('duration_seconds', '—')} |")
    (args.out / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0 if summary["passed_runs"] == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
