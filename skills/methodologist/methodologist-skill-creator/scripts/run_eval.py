#!/usr/bin/env python3
"""Триггер-бенчмарк описания скилла: срабатывает ли скилл на нужных запросах.

Upstream-скилл запускал `claude -p` и смотрел поток событий. Здесь прогон идёт
через сервер OpenCode (scripts/oc_client.py): для каждого запроса создаётся
отдельная сессия в отдельном каталоге, где лежит копия проверяемого скилла.
Сработал — модель вызвала инструмент `skill` с этим скиллом; как только это
произошло, прогон останавливается: дальше модель делает задачу, а нам важен
сам факт, что скилл взяли.

Использование:
    python3 scripts/run_eval.py --eval-set evals/trigger-set.json \
        --skill-path skills/methodologist-skill-creator --runs-per-query 2
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import oc_client  # noqa: E402
from utils import parse_skill_md, set_description  # noqa: E402


SKILLS_ROOT = Path(__file__).resolve().parents[3] / "skills"


def run_single_query(
    query: str,
    skill_name: str,
    skill_path: Path,
    description: str,
    timeout: float,
    model: str | None,
    agent: str,
    workdir_root: Path,
    all_skills: bool = False,
    prepare: bool = True,
    profile: str = "read-only",
    stop_after_skills: int | None = None,
) -> dict:
    """Один прогон запроса: сработал скилл или нет.

    `all_skills` кладёт в каталог прогона все скиллы дерева: так измеряется выбор в реальных условиях.
    По умолчанию в каталоге лежит только проверяемый скилл — строгий протокол.
    """
    workdir = workdir_root / uuid.uuid4().hex if prepare else workdir_root
    try:
        if prepare:
            skills = [skill_path]
            if all_skills:
                skills = sorted(path.parent for path in SKILLS_ROOT.rglob("SKILL.md"))
            oc_client.prepare_workdir(workdir, skills)
            skill_md = workdir / ".opencode" / "skills" / skill_name / "SKILL.md"
            if skill_md.exists():
                set_description(skill_md, description)
        result = oc_client.run(
            query,
            workdir,
            model=model,
            agent=agent,
            timeout=timeout,
            permissions=profile,
            stop_on_skill=skill_name,
            prepare=prepare,
            stop_after_skills=stop_after_skills,
        )
        return {
            "triggered": oc_client.triggered(result, skill_name),
            "text": result.get("text", "")[:500],
            "skills_used": result.get("skills_used", []),
            "tokens": result.get("tokens", {}),
            "duration_seconds": result.get("duration_seconds"),
            "error": result.get("error"),
            "workdir": result.get("workdir"),
        }
    except oc_client.OcError as error:
        return {"triggered": False, "text": "", "skills_used": [], "tokens": {},
                "duration_seconds": None, "error": str(error)}
    finally:
        if prepare:
            shutil.rmtree(workdir, ignore_errors=True)


def run_eval(
    eval_set: list[dict],
    skill_name: str,
    skill_path: Path,
    description: str,
    num_workers: int,
    timeout: float,
    runs_per_query: int,
    trigger_threshold: float,
    model: str | None,
    agent: str,
    workdir_root: Path,
) -> dict:
    """Прогоняет весь eval-набор и считает долю срабатываний."""
    results: list[dict] = []
    with ThreadPoolExecutor(max_workers=max(1, num_workers)) as executor:
        futures = {}
        for item in eval_set:
            for _ in range(runs_per_query):
                future = executor.submit(
                    run_single_query,
                    item["query"],
                    skill_name,
                    skill_path,
                    description,
                    timeout,
                    model,
                    agent,
                    workdir_root,
                )
                futures[future] = item
        for future in as_completed(futures):
            item = futures[future]
            try:
                outcome = future.result()
            except Exception as error:  # noqa: BLE001 — прогон не должен ронять весь набор
                print(f"Warning: запрос не отработал: {error}", file=sys.stderr)
                outcome = {"triggered": False, "error": str(error)}
            results.append({
                "query": item["query"],
                "should_trigger": bool(item["should_trigger"]),
                "triggered": outcome["triggered"],
                "skills_used": outcome.get("skills_used", []),
                "error": outcome.get("error"),
            })

    grouped: dict[str, list[bool]] = {}
    for row in results:
        grouped.setdefault(row["query"], []).append(row["triggered"])

    by_query: dict[str, dict] = {}
    for row in results:
        by_query.setdefault(row["query"], row)

    summary_rows: list[dict] = []
    for query, triggers in grouped.items():
        item = by_query[query]
        trigger_rate = sum(1 for value in triggers if value) / len(triggers)
        should = item["should_trigger"]
        passed = trigger_rate >= trigger_threshold if should else trigger_rate < trigger_threshold
        summary_rows.append({
            "query": query,
            "should_trigger": should,
            "trigger_rate": round(trigger_rate, 3),
            "triggers": sum(1 for value in triggers if value),
            "runs": len(triggers),
            "pass": passed,
        })

    summary_rows.sort(key=lambda row: (not row["should_trigger"], row["query"]))
    passed = sum(1 for row in summary_rows if row["pass"])
    return {
        "skill_name": skill_name,
        "description": description,
        "results": summary_rows,
        "summary": {
            "total": len(summary_rows),
            "passed": passed,
            "failed": len(summary_rows) - passed,
            "score": round(passed / len(summary_rows), 4) if summary_rows else 0.0,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Триггер-бенчмарк описания скилла")
    parser.add_argument("--eval-set", required=True, help="JSON: [{query, should_trigger}]")
    parser.add_argument("--skill-path", required=True, help="Каталог проверяемого скилла")
    parser.add_argument("--description", default=None, help="Описание под проверкой (по умолчанию — из SKILL.md)")
    parser.add_argument("--num-workers", type=int, default=4, help="Сколько прогонов идёт одновременно")
    parser.add_argument("--timeout", type=float, default=120, help="Таймаут одного прогона, с")
    parser.add_argument("--runs-per-query", type=int, default=2, help="Сколько раз гонять один запрос")
    parser.add_argument("--trigger-threshold", type=float, default=0.5, help="Доля срабатываний, при которой запрос засчитан")
    parser.add_argument("--model", default=None, help="provider/id; по умолчанию — модель текущей сессии")
    parser.add_argument("--agent", default="build", help="Агент прогона")
    parser.add_argument("--workdir", default="/tmp/skill-creator-evals", help="Каталог временных прогонов")
    parser.add_argument("--out", default=None, help="Куда сохранить результат JSON")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    eval_set = json.loads(Path(args.eval_set).read_text(encoding="utf-8"))
    if isinstance(eval_set, dict):
        eval_set = eval_set.get("evals", [])
    skill_path = Path(args.skill_path).expanduser().resolve()
    if not (skill_path / "SKILL.md").exists():
        print(f"Error: в каталоге {skill_path} нет SKILL.md", file=sys.stderr)
        return 1

    name, original_description, _ = parse_skill_md(skill_path)
    description = args.description or original_description
    if args.verbose:
        print(f"Скилл: {name}\nОписание: {description}", file=sys.stderr)

    output = run_eval(
        eval_set=eval_set,
        skill_name=name,
        skill_path=skill_path,
        description=description,
        num_workers=args.num_workers,
        timeout=args.timeout,
        runs_per_query=args.runs_per_query,
        trigger_threshold=args.trigger_threshold,
        model=args.model,
        agent=args.agent,
        workdir_root=Path(args.workdir),
    )

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Результат: {out_path}", file=sys.stderr)

    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
