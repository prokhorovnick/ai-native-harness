#!/usr/bin/env python3
"""Проверка всех ID реестра на итоговом дереве (W7.02).

Для каждого ID из `tests/coverage.json` выполняются его проверки:

* `tests/<файл>.py::Класс::метод` — unit-тест;
* `<сценарий>` — результат прогона сценариев (`--scenarios-report`);
* `doc:<путь>`, `zephyr:<путь>` — доказательство живого окружения: файл существует и непуст.

ID считается пройденным, только если пройдены все его проверки. Отсутствующие данные — «не измерено»,
провал любой проверки — «провален». С `--update` статус пройденных ID в реестре становится `verified`,
проваленных — `blocked`; остальные не меняются.

Запуск:
    python3 tests/run_coverage.py --scenarios-report /tmp/opencode/runs/w7-02/report.json \
        [--scenarios-report /tmp/opencode/runs/w7-05/report.json] \
        --out docs/processes/w7-02-coverage.json [--zephyr-root /data/projects/zephyr] [--update]
"""
from __future__ import annotations

import argparse
import io
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COVERAGE = ROOT / "tests" / "coverage.json"
PASSED, FAILED, UNMEASURED = "пройден", "провален", "не измерено"


def unit_id(check: str) -> str:
    path, cls, method = check.split("::")
    return f"{path.split('/')[-1][:-3]}.{cls}.{method}"


def run_units(checks: list[str]) -> dict[str, str]:
    """Запустить unit-тесты и вернуть вердикт по каждой ссылке."""
    if not checks:
        return {}
    sys.path.insert(0, str(ROOT / "tests"))
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    for check in checks:
        path, cls, method = check.split("::")
        module = __import__(path.split("/")[-1][:-3])
        suite.addTests(loader.loadTestsFromName(method, getattr(module, cls)))
    result = unittest.TestResult()
    suite.run(result)
    failed = {test.id() for test, _ in result.failures + result.errors}
    skipped = {test.id() for test, _ in result.skipped}
    verdicts = {}
    for check in checks:
        ident = unit_id(check)
        verdicts[check] = FAILED if ident in failed else (UNMEASURED if ident in skipped else PASSED)
    return verdicts


def scenario_verdicts(report: dict | None, names: list[str]) -> dict[str, str]:
    results: dict[str, list[dict]] = {}
    for item in (report or {}).get("results", []):
        results.setdefault(item.get("id"), []).append(item)
    verdicts = {}
    for name in names:
        clean = [item for item in results.get(name, []) if not item.get("infra")]
        if not clean:
            verdicts[name] = UNMEASURED
        else:
            verdicts[name] = PASSED if all(item.get("passed") for item in clean) else FAILED
    return verdicts


def evidence_verdicts(checks: list[str], zephyr_root: Path) -> dict[str, str]:
    verdicts = {}
    for check in checks:
        if check.startswith("doc:"):
            path = ROOT / check[4:]
        elif check.startswith("zephyr:"):
            path = zephyr_root / check[7:]
        else:
            continue
        verdicts[check] = PASSED if path.exists() and (path.is_dir() or path.stat().st_size > 0) else UNMEASURED
    return verdicts


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenarios-report", type=Path, action="append", default=[],
                        help="отчёт прогонов сценариев; можно указать несколько (базовые и остальные)")
    parser.add_argument("--zephyr-root", type=Path, default=Path("/data/projects/zephyr"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--update", action="store_true", help="записать статусы пройденных и проваленных ID в реестр")
    args = parser.parse_args()
    data = json.loads(COVERAGE.read_text(encoding="utf-8"))
    ids = data["ids"]
    report = {"results": []}
    for path in args.scenarios_report:
        if path.is_file():
            report["results"] += json.loads(path.read_text(encoding="utf-8")).get("results", [])

    unit_checks = sorted({check for item in ids for check in item["checks"] if check.startswith("tests/")})
    scenario_checks = sorted({check for item in ids for check in item["checks"] if not check.startswith(("tests/", "doc:", "zephyr:"))})
    evidence_checks = sorted({check for item in ids for check in item["checks"] if check.startswith(("doc:", "zephyr:"))})
    verdicts = {**run_units(unit_checks), **scenario_verdicts(report, scenario_checks),
                **evidence_verdicts(evidence_checks, args.zephyr_root)}

    rows = []
    for item in ids:
        details = [{"check": check, "verdict": verdicts.get(check, UNMEASURED)} for check in item["checks"]]
        states = {detail["verdict"] for detail in details}
        verdict = FAILED if FAILED in states else (PASSED if states == {PASSED} else UNMEASURED)
        rows.append({"id": item["id"], "kind": item["kind"], "title": item["title"], "verdict": verdict, "checks": details})
    summary = {"ids": len(rows), PASSED: sum(1 for row in rows if row["verdict"] == PASSED),
               FAILED: sum(1 for row in rows if row["verdict"] == FAILED),
               UNMEASURED: sum(1 for row in rows if row["verdict"] == UNMEASURED),
               "scenarios_reports": [str(path) for path in args.scenarios_report if path.is_file()]}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.update:
        status = {row["id"]: ("verified" if row["verdict"] == PASSED else "blocked" if row["verdict"] == FAILED else "planned") for row in rows}
        for item in ids:
            item["status"] = status[item["id"]]
        COVERAGE.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for row in rows:
        if row["verdict"] != PASSED:
            bad = [f"{detail['check']}: {detail['verdict']}" for detail in row["checks"] if detail["verdict"] != PASSED]
            print(f"{row['id']:8} {row['verdict']:12} {'; '.join(bad)[:200]}")
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if summary[FAILED] == 0 and summary[UNMEASURED] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
