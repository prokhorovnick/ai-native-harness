#!/usr/bin/env python3
"""Цикл оптимизации описания скилла: замер → правка → замер.

Логика upstream-скилла сохранена (train/test, слепой history, выбор лучшего
по test-оценке), но модель зовётся через сервер OpenCode, а не через `claude -p`.

Использование:
    python3 scripts/run_loop.py --eval-set evals/trigger-set.json \
        --skill-path skills/<скилл> --max-iterations 3 --runs-per-query 2
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from generate_report import generate_html  # noqa: E402
from improve_description import improve_description  # noqa: E402
from run_eval import run_eval  # noqa: E402
from utils import parse_skill_md  # noqa: E402


def split_eval_set(eval_set: list[dict], holdout: float, seed: int = 42) -> tuple[list[dict], list[dict]]:
    """Делит набор на train и test, сохраняя пропорцию срабатываний."""
    random.seed(seed)
    trigger = [item for item in eval_set if item["should_trigger"]]
    no_trigger = [item for item in eval_set if not item["should_trigger"]]
    random.shuffle(trigger)
    random.shuffle(no_trigger)

    test_size = max(1, int(len(trigger) * holdout)) if trigger else 0
    no_trigger_test_size = max(1, int(len(no_trigger) * holdout)) if no_trigger else 0

    test_set = trigger[:test_size] + no_trigger[:no_trigger_test_size]
    train_set = trigger[test_size:] + no_trigger[no_trigger_test_size:]
    return train_set, test_set


def run_loop(
    eval_set: list[dict],
    skill_path: Path,
    description_override: str | None = None,
    num_workers: int = 4,
    timeout: float = 120,
    max_iterations: int = 3,
    runs_per_query: int = 2,
    trigger_threshold: float = 0.5,
    holdout: float = 0.4,
    model: str | None = None,
    agent: str = "build",
    verbose: bool = False,
    live_report_path: Path | None = None,
    log_dir: Path | None = None,
    workdir_root: Path | None = None,
) -> dict:
    """Прогоняет цикл и возвращает историю и лучшее описание."""
    workdir_root = workdir_root or Path("/tmp/skill-creator-evals")
    name, original_description, content = parse_skill_md(skill_path)
    current_description = description_override or original_description

    train_set, test_set = split_eval_set(eval_set, holdout) if holdout > 0 else (eval_set, [])
    if verbose:
        print(f"train: {len(train_set)}, test: {len(test_set)}", file=sys.stderr)

    history: list[dict] = []
    exit_reason = "unknown"

    for iteration in range(1, max_iterations + 1):
        if verbose:
            print(f"\n{'='*60}\nИтерация {iteration}/{max_iterations}\nОписание: {current_description}\n{'='*60}", file=sys.stderr)

        started = time.time()
        all_results = run_eval(
            eval_set=train_set + test_set,
            skill_name=name,
            skill_path=skill_path,
            description=current_description,
            num_workers=num_workers,
            timeout=timeout,
            runs_per_query=runs_per_query,
            trigger_threshold=trigger_threshold,
            model=model,
            agent=agent,
            workdir_root=workdir_root,
        )
        elapsed = time.time() - started

        train_queries = {item["query"] for item in train_set}
        train_rows = [row for row in all_results["results"] if row["query"] in train_queries]
        test_rows = [row for row in all_results["results"] if row["query"] not in train_queries]

        train_passed = sum(1 for row in train_rows if row["pass"])
        train_total = len(train_rows)
        train_summary = {"passed": train_passed, "failed": train_total - train_passed, "total": train_total}
        train_results = {"results": train_rows, "summary": train_summary}

        if test_rows:
            test_passed = sum(1 for row in test_rows if row["pass"])
            test_total = len(test_rows)
            test_summary = {"passed": test_passed, "failed": test_total - test_passed, "total": test_total}
            test_results = {"results": test_rows, "summary": test_summary}
        else:
            test_summary = None
            test_results = None

        history.append({
            "iteration": iteration,
            "description": current_description,
            "train_passed": train_summary["passed"],
            "train_failed": train_summary["failed"],
            "train_total": train_summary["total"],
            "train_results": train_results["results"],
            "test_passed": test_summary["passed"] if test_summary else None,
            "test_failed": test_summary["failed"] if test_summary else None,
            "test_total": test_summary["total"] if test_summary else None,
            "test_results": test_results["results"] if test_results else None,
            "passed": train_summary["passed"],
            "failed": train_summary["failed"],
            "total": train_summary["total"],
            "results": train_results["results"],
        })

        if live_report_path:
            partial = {
                "original_description": original_description,
                "best_description": current_description,
                "best_score": "идёт",
                "iterations_run": len(history),
                "holdout": holdout,
                "train_size": len(train_set),
                "test_size": len(test_set),
                "history": history,
            }
            live_report_path.parent.mkdir(parents=True, exist_ok=True)
            live_report_path.write_text(generate_html(partial, auto_refresh=True, skill_name=name), encoding="utf-8")

        if verbose:
            print(f"train: {train_passed}/{train_total} ({elapsed:.0f}s)", file=sys.stderr)
            if test_summary:
                print(f"test:  {test_summary['passed']}/{test_summary['total']}", file=sys.stderr)

        if train_summary["failed"] == 0:
            exit_reason = f"all_passed (итерация {iteration})"
            break
        if iteration == max_iterations:
            exit_reason = f"max_iterations ({max_iterations})"
            break

        # Оценки test не показываем модели: иначе она подстроится под них
        blinded_history = [
            {key: value for key, value in attempt.items() if not key.startswith("test_")}
            for attempt in history
        ]
        new_description = improve_description(
            skill_name=name,
            skill_content=content,
            current_description=current_description,
            eval_results=train_results,
            history=blinded_history,
            model=model,
            agent=agent,
            timeout=timeout,
            log_dir=log_dir,
            iteration=iteration,
        )
        if verbose:
            print(f"Новое описание: {new_description}", file=sys.stderr)
        current_description = new_description

    if test_set:
        best = max(history, key=lambda attempt: attempt["test_passed"] or 0)
        best_score = f"{best['test_passed']}/{best['test_total']}"
    else:
        best = max(history, key=lambda attempt: attempt["train_passed"])
        best_score = f"{best['train_passed']}/{best['train_total']}"

    return {
        "exit_reason": exit_reason,
        "original_description": original_description,
        "best_description": best["description"],
        "best_score": best_score,
        "best_train_score": f"{best['train_passed']}/{best['train_total']}",
        "best_test_score": f"{best['test_passed']}/{best['test_total']}" if test_set else None,
        "final_description": current_description,
        "iterations_run": len(history),
        "holdout": holdout,
        "train_size": len(train_set),
        "test_size": len(test_set),
        "history": history,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Цикл оптимизации описания скилла")
    parser.add_argument("--eval-set", required=True, help="JSON: [{query, should_trigger}]")
    parser.add_argument("--skill-path", required=True, help="Каталог скилла")
    parser.add_argument("--description", default=None, help="Начальное описание (по умолчанию — из SKILL.md)")
    parser.add_argument("--num-workers", type=int, default=4)
    parser.add_argument("--timeout", type=float, default=120, help="Таймаут прогона, с")
    parser.add_argument("--max-iterations", type=int, default=3)
    parser.add_argument("--runs-per-query", type=int, default=2)
    parser.add_argument("--trigger-threshold", type=float, default=0.5)
    parser.add_argument("--holdout", type=float, default=0.4, help="Доля набора, отложенная под test (0 — выключить)")
    parser.add_argument("--model", default=None, help="provider/id; по умолчанию — модель текущей сессии")
    parser.add_argument("--agent", default="build")
    parser.add_argument("--workdir", default="/tmp/skill-creator-evals")
    parser.add_argument("--report", default=None, help="Путь к HTML-отчёту")
    parser.add_argument("--results-dir", default=None, help="Каталог для результатов (results.json, отчёт, логи)")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    eval_set = json.loads(Path(args.eval_set).read_text(encoding="utf-8"))
    if isinstance(eval_set, dict):
        eval_set = eval_set.get("evals", [])
    skill_path = Path(args.skill_path).expanduser().resolve()
    if not (skill_path / "SKILL.md").exists():
        print(f"Error: в каталоге {skill_path} нет SKILL.md", file=sys.stderr)
        return 1

    name, _, _ = parse_skill_md(skill_path)

    results_dir = None
    if args.results_dir:
        results_dir = Path(args.results_dir) / time.strftime("%Y-%m-%d_%H%M%S")
        results_dir.mkdir(parents=True, exist_ok=True)
    log_dir = results_dir / "logs" if results_dir else None

    report_path = Path(args.report) if args.report else (results_dir / "report.html" if results_dir else None)

    output = run_loop(
        eval_set=eval_set,
        skill_path=skill_path,
        description_override=args.description,
        num_workers=args.num_workers,
        timeout=args.timeout,
        max_iterations=args.max_iterations,
        runs_per_query=args.runs_per_query,
        trigger_threshold=args.trigger_threshold,
        holdout=args.holdout,
        model=args.model,
        agent=args.agent,
        verbose=args.verbose,
        live_report_path=report_path,
        log_dir=log_dir,
        workdir_root=Path(args.workdir),
    )

    payload = json.dumps(output, ensure_ascii=False, indent=2)
    print(payload)
    if results_dir:
        (results_dir / "results.json").write_text(payload, encoding="utf-8")
    if report_path:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(generate_html(output, auto_refresh=False, skill_name=name), encoding="utf-8")
        print(f"Отчёт: {report_path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
