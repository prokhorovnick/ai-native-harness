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
import hashlib
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness_runner as runner  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


INFRA_MARKERS = ("rate limit", "rate-limit", "quota", "timeout", "connection reset", "сбой прогона", "сервер недоступен", "http 5", "http 4",
                  "сессия удалена снаружи", "connection lost", "und_err_socket", "provider.transport", "other side closed",
                  "не найден в реестре проекта", "agent not found")


def is_infra_failure(result: dict) -> bool:
    """Инфраструктурный сбой: провайдер, сеть, таймаут. Проверки при нём не засчитываются."""
    error = result.get("error")
    if not error:
        return False
    text = (json.dumps(error, ensure_ascii=False) if isinstance(error, dict) else str(error)).lower()
    return any(marker in text for marker in INFRA_MARKERS)


HARNESS_FILES = ("tests/harness_runner.py", "tests/run_scenarios.py",
                 "skills/methodologist/methodologist-skill-creator/scripts/oc_client.py",
                 "tests/fixtures/blocked-tools-plugin/index.js")


def _digest(root: Path, relative: list[str]) -> str:
    """Отпечаток содержимого файлов: путь и содержимое каждого."""
    hasher = hashlib.sha256()
    for name in relative:
        path = root / name
        if not path.is_file():
            continue
        hasher.update(name.encode("utf-8") + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    return hasher.hexdigest()


def tree_id(root: Path, tree: str) -> str:
    """Версия дерева прогона: для `current` — содержимое скиллов и ролей, для `ref` — разрешённый коммит."""
    if tree == "current":
        files = sorted(path.relative_to(root).as_posix() for name in ("skills", "agents")
                       for path in (root / name).rglob("*") if path.is_file())
        return "current:" + _digest(root, files)
    ref = tree.split(":", 1)[1] if ":" in tree else tree
    resolved = subprocess.run(["git", "rev-parse", "--verify", f"{ref}^{{commit}}"], cwd=root,
                              capture_output=True, text=True)
    return f"{tree}:{resolved.stdout.strip()}" if resolved.returncode == 0 else tree


def conditions(root: Path, scenario_path: Path, tree: str, model: str | None) -> dict:
    """Условия прогона: версия дерева, модель, сценарий и оснастка."""
    return {
        "tree": tree_id(root, tree),
        "model": model or "",
        "scenario": hashlib.sha256(scenario_path.read_bytes()).hexdigest(),
        "harness": _digest(root, list(HARNESS_FILES)),
    }


def stale_reason(saved: dict | None, current: dict) -> str:
    """Чем сохранённые условия отличаются от текущих; пустая строка — прогон пригоден."""
    if saved is None:
        return "условия прогона не записаны"
    names = {"tree": "дерево", "model": "модель", "scenario": "сценарий", "harness": "оснастка"}
    changed = [label for key, label in names.items() if saved.get(key) != current.get(key)]
    return f"изменены: {', '.join(changed)}" if changed else ""


def run_one(scenario: dict, tree: str, out: Path, model: str | None, run: int, resume: bool = False,
            scenario_path: Path | None = None, root: Path = ROOT) -> dict:
    run_dir = out / scenario["id"] / f"run-{run}"
    try:
        trace_file = run_dir / "trace.json"
        conditions_file = run_dir / "conditions.json"
        current = conditions(root, scenario_path or root / "tests" / "scenarios" / f"{scenario['id']}.json", tree, model)
        trace = None
        stale = ""
        if resume and trace_file.is_file():
            # Прогон с инфраструктурным сбоем не считается сделанным: его запускаем заново.
            # Сделанный прогон пригоден, только если условия совпадают: версия дерева, модель, сценарий, оснастка.
            existing = json.loads(trace_file.read_text(encoding="utf-8"))
            saved = json.loads(conditions_file.read_text(encoding="utf-8")) if conditions_file.is_file() else None
            stale = stale_reason(saved, current)
            if not stale and not is_infra_failure(existing):
                trace = existing
        if trace is None:
            trace = runner.run_scenario(scenario, tree, run_dir, model)
            conditions_file.write_text(json.dumps(current, ensure_ascii=False, indent=1), encoding="utf-8")
        checks = runner.evaluate(trace, scenario.get("assert", []))
        violations = (trace.get("isolation") or {}).get("violations") or []
        if violations:
            checks.append({"type": "isolation", "value": None, "ok": False, "detail": "; ".join(violations)[:300]})
        return {
            "id": scenario["id"],
            "run": run,
            "infra": is_infra_failure(trace),
            "model": trace["model"],
            "agent_registered": trace["agent_registered"],
            "stopped_early": trace["stopped_early"],
            "error": trace["error"],
            "duration_seconds": trace["duration_seconds"],
            "tokens": trace["tokens"],
            "skills_used": trace["skills_used"],
            "isolation": trace.get("isolation"),
            "checks": checks,
            "passed": all(check["ok"] for check in checks),
            "trace": str(run_dir / "trace.json"),
            **({"stale": stale} if stale else {}),
        }
    except Exception as error:  # noqa: BLE001 — сбой прогона фиксируется в отчёте
        return {"id": scenario["id"], "run": run, "model": model, "error": f"сбой прогона: {error}",
                "checks": [], "passed": False, "trace": None, "infra": True}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tree", default="current", help="current или ref:<git-ref>")
    parser.add_argument("--model", default=None)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--only", default=None, help="префиксы идентификаторов через запятую")
    parser.add_argument("--exact", action="store_true", help="--only трактуется как точные идентификаторы")
    parser.add_argument("--resume", action="store_true", help="не перезапускать прогоны, у которых уже есть trace.json")
    args = parser.parse_args()

    paths = sorted((ROOT / "tests" / "scenarios").glob("*.json"))
    scenarios = [(path, json.loads(path.read_text(encoding="utf-8"))) for path in paths]
    if args.only:
        names = tuple(item.strip() for item in args.only.split(",") if item.strip())
        # точный отбор нужен для сравнения с базовым прогоном: префикс T01 выбрал бы и T10–T19
        scenarios = [item for item in scenarios if (item[1]["id"] in names if args.exact else item[1]["id"].startswith(names))]
    args.out.mkdir(parents=True, exist_ok=True)

    jobs = [(path, scenario, run) for path, scenario in scenarios for run in range(1, args.runs + 1)]
    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        results = list(pool.map(
            lambda job: run_one(job[1], args.tree, args.out, args.model, job[2], args.resume, job[0]), jobs))

    by_scenario: dict[str, list[dict]] = {}
    for item in results:
        by_scenario.setdefault(item["id"], []).append(item)
    table: list[dict] = []
    for sid, runs in by_scenario.items():
        clean = [run for run in runs if not run.get("infra")]
        infra = len(runs) - len(clean)
        passed = sum(1 for run in clean if run["passed"])
        if not clean:
            status = "не измерено"
        elif passed == len(clean):
            status = "пройден"
        elif passed:
            status = "нестабилен"
        else:
            status = "провален"
        table.append({"id": sid, "clean_runs": len(clean), "passed": passed,
                      "rate": round(passed / len(clean), 3) if clean else None,
                      "infra_failures": infra, "status": status})
    summary = {
        "tree": args.tree,
        "model": args.model,
        "scenarios": len(by_scenario),
        "runs": len(results),
        "infra_failures": sum(1 for item in results if item.get("infra")),
        "clean_runs": sum(1 for item in results if not item.get("infra")),
        "stale_runs": sum(1 for item in results if item.get("stale")),
        "table": table,
        "results": results,
    }
    (args.out / "report.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [f"# Отчёт прогонов: {args.tree}", "",
             f"Модель: {args.model or 'модель сессии'}; сценариев: {len(by_scenario)}; прогонов: {len(results)}; "
             f"чистых: {summary['clean_runs']}; инфраструктурных сбоев: {summary['infra_failures']}", "",
             "| Сценарий | Чистых прогонов | Успешных | Доля успеха | Инфра-сбоев | Статус |", "|---|---|---|---|---|---|"]
    for row in table:
        rate = f"{row['rate']:.0%}" if row["rate"] is not None else "—"
        lines.append(f"| {row['id']} | {row['clean_runs']} | {row['passed']} | {rate} | {row['infra_failures']} | {row['status']} |")
    failed_details: list[str] = []
    for item in results:
        if item.get("infra") or item["passed"]:
            continue
        checks = [f"{check['type']}: {check['detail'][:90]}" for check in item["checks"] if not check["ok"]]
        failed_details.append(f"- {item['id']} прогон {item['run']}: " + ("; ".join(checks) or str(item.get("error"))[:120]))
    if failed_details:
        lines += ["", "## Провалы по существу (чистые прогоны)", ""] + failed_details
    stale = [f"- {item['id']} прогон {item['run']}: {item['stale']}" for item in results if item.get("stale")]
    if stale:
        lines += ["", "## Перезапущено из-за изменения условий", ""] + stale
    (args.out / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0 if all(row["status"] == "пройден" for row in table) else 1


if __name__ == "__main__":
    raise SystemExit(main())
