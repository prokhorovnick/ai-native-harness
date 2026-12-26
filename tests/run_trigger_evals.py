#!/usr/bin/env python3
"""Общий прогон триггерных наборов скиллов: `tests/skills/<id>/trigger-set.json`.

Для каждого зарегистрированного набора запросы прогоняются через сервер OpenCode
так же, как в `run_eval.py` скилла `methodologist-skill-creator`: в отдельном
каталоге лежит копия только проверяемого скилла; сработал — модель вызвала
инструмент `skill` с этим скиллом.

Устойчивость и объём:

  * результат пишется по ходу: после каждого набора — файл `<out>/sets/<id>.json`;
    потеря сессии не обнуляет уже сделанное, повторный запуск продолжает с
    незавершённых наборов;
  * обрыв связи, перезапуск сервера и таймаут — инфраструктурный сбой: прогон
    повторяется не больше `--attempts` попыток и не засчитывается;
  * `--rerun-failed` добавляет по одному прогону только тем запросам, которые
    не прошли или не измерены, чтобы отделить шум от дефекта.

Использование:
    python3 tests/run_trigger_evals.py --model zai/glm-4.5-air --out /tmp/opencode/runs/triggers \
        [--only infra-] [--jobs 2] [--runs 1] [--rerun-failed] [--force]
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "skills" / "methodologist" / "methodologist-skill-creator" / "scripts"))

import oc_client  # noqa: E402
import run_eval  # noqa: E402
from utils import parse_skill_md  # noqa: E402

INFRA_MARKERS = (
    "rate limit", "rate-limit", "quota", "timeout", "timed out", "таймаут", "connection reset",
    "connectionreset", "connectionrefused", "connection refused", "remotedisconnected", "broken pipe",
    "urlopen error", "сервер недоступен", "http 5", "http 4", "agent not found", "skill not found",
    "session not found", "сессия удалена снаружи", "object has no attribute 'get'",
    "connection lost", "und_err_socket", "provider.transport", "other side closed",
)


def is_infra(error: object) -> bool:
    text = (json.dumps(error, ensure_ascii=False) if isinstance(error, dict) else str(error or "")).lower()
    return any(marker in text for marker in INFRA_MARKERS)


def skill_path(skill_id: str) -> Path | None:
    matches = sorted(path.parent for path in (ROOT / "skills").rglob("SKILL.md") if path.parent.name == skill_id)
    return matches[0] if matches else None


def prepare_root(root: Path, skills: list[Path]) -> None:
    """Общий каталог набора (каталог сессии-владельца): в нём лежат только скиллы набора."""
    shutil.rmtree(root / ".opencode" / "skills", ignore_errors=True)
    oc_client.prepare_workdir(root, skills)
    time.sleep(2.0)  # сервер перечитывает скиллы каталога


def run_query(query: str, name: str, path: Path, description: str, timeout: float, model: str | None,
              workdir: Path, attempts: int, all_skills: bool = False, prepare: bool = True,
              profile: str = "read-only", stop_after_skills: int | None = None) -> dict:
    """Один прогон запроса. Любое исключение и известный сбой связи — инфраструктурный сбой: повтор."""
    outcome: dict = {"triggered": False, "error": "не запускался"}
    for attempt in range(max(1, attempts)):
        try:
            outcome = run_eval.run_single_query(query, name, path, description, timeout, model, "build", workdir, all_skills, prepare, profile,
                                                stop_after_skills)
        except Exception as error:  # noqa: BLE001 — обрыв связи, перезапуск сервера, таймаут
            outcome = {"triggered": False, "error": f"{type(error).__name__}: {error}"}
        if not is_infra(outcome.get("error")):
            break
        if attempt + 1 < max(1, attempts):
            # После перезапуска OpenCode адрес сервера меняется: сбрасываем кэш,
            # чтобы следующая попытка нашла сервер заново.
            oc_client._SERVER_URL_CACHE = None
            time.sleep(min(60, 15 * (attempt + 1)))
    return {"triggered": bool(outcome.get("triggered")), "error": outcome.get("error"),
            "skills_used": outcome.get("skills_used") or [], "workdir": outcome.get("workdir")}


def evaluate(data: dict, threshold: float) -> dict:
    """Свод по набору: доля срабатываний на чистых прогонах, статус каждого запроса."""
    rows: list[dict] = []
    infra = 0
    for row in data["rows"]:
        clean = [run for run in row["runs"] if not is_infra(run.get("error"))]
        infra += len(row["runs"]) - len(clean)
        if not clean:
            rows.append({"query": row["query"], "should_trigger": row["should_trigger"], "status": "не измерено",
                         "rate": None, "runs": 0})
            continue
        rate = sum(1 for run in clean if run["triggered"]) / len(clean)
        passed = rate >= threshold if row["should_trigger"] else rate < threshold
        rows.append({"query": row["query"], "should_trigger": row["should_trigger"],
                     "status": "пройден" if passed else "провален", "rate": round(rate, 3), "runs": len(clean)})
    failed = sum(1 for row in rows if row["status"] == "провален")
    unmeasured = sum(1 for row in rows if row["status"] == "не измерено")
    status = "пройден" if not failed and not unmeasured else ("не измерено" if not failed else "провален")
    return {"rows": rows, "summary": {"id": data["id"], "queries": len(rows), "passed": len(rows) - failed - unmeasured,
                                      "failed": failed, "unmeasured": unmeasured, "infra": infra, "status": status}}


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", default=None)
    parser.add_argument("--out", type=Path, required=True, help="каталог результатов (наборы и свод)")
    parser.add_argument("--workdir", type=Path, default=None, help="временные каталоги прогонов; по умолчанию <out>/work")
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--runs", type=int, default=1, help="прогонов на запрос")
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--threshold", type=float, default=0.5)
    parser.add_argument("--attempts", type=int, default=5, help="попыток на прогон при инфраструктурном сбое")
    parser.add_argument("--only", default=None, help="префиксы идентификаторов через запятую")
    parser.add_argument("--exact", action="store_true", help="--only трактуется как точные идентификаторы")
    parser.add_argument("--rerun-failed", action="store_true", help="добавить по прогону проваленным запросам")
    parser.add_argument("--force", action="store_true", help="перезапустить наборы, у которых уже есть файл")
    parser.add_argument("--root", type=Path, default=None,
                        help="общий каталог сессии-владельца (HARNESS_RUN_PARENT_ID): прогоны набора идут в нём, "
                             "отдельные каталоги не создаются")
    parser.add_argument("--no-prepare", action="store_true",
                        help="не пересобирать скиллы общего каталога (они уже на месте): нужно для параллельных проходов")
    parser.add_argument("--stop-after-skills", type=int, default=None,
                        help="остановить прогон, когда модель загрузила указанное число скиллов (первый выбор)")
    parser.add_argument("--profile", choices=("read-only", "skill-only"), default="read-only",
                        help="skill-only — разрешена только загрузка скиллов: измеряется выбор скилла")
    parser.add_argument("--context", choices=("single", "all"), default="single",
                        help="single — в каталоге прогона только проверяемый скилл (строгий протокол); "
                             "all — все скиллы дерева (выбор в реальных условиях)")
    args = parser.parse_args()

    sets = sorted((ROOT / "tests" / "skills").glob("*/trigger-set.json"))
    if args.only:
        prefixes = tuple(item.strip() for item in args.only.split(",") if item.strip())
        sets = [path for path in sets if (path.parent.name in prefixes if args.exact else path.parent.name.startswith(prefixes))]
    sets_dir = args.out / "sets"
    sets_dir.mkdir(parents=True, exist_ok=True)
    workdir = args.workdir or args.out / "work"
    workdir.mkdir(parents=True, exist_ok=True)

    started = time.time()
    for set_path in sets:
        skill_id = set_path.parent.name
        result_file = sets_dir / f"{skill_id}.json"
        existing = json.loads(result_file.read_text(encoding="utf-8")) if result_file.exists() else None
        if existing and not args.force and not args.rerun_failed:
            print(f"{skill_id}: взят готовый результат", flush=True)
            continue
        path = skill_path(skill_id)
        if path is None:
            print(f"{skill_id}: скилл не найден", flush=True)
            continue
        name, description, _ = parse_skill_md(path)
        queries = [(item["query"], bool(item["should_trigger"])) for item in json.loads(set_path.read_text(encoding="utf-8"))]
        if existing and args.rerun_failed:
            failed = {row["query"] for row in evaluate(existing, args.threshold)["rows"] if row["status"] != "пройден"}
            jobs = [job for job in queries if job[0] in failed]
            rows = {row["query"]: row for row in existing["rows"]}
        else:
            jobs = [job for job in queries for _ in range(args.runs)]
            rows = {query: {"query": query, "should_trigger": flag, "runs": []} for query, flag in queries}
        if not jobs:
            print(f"{skill_id}: запросов для повтора нет", flush=True)
            continue
        prepare = args.root is None
        if args.root is not None:
            skills = [path] if args.context == "single" else sorted(item.parent for item in (ROOT / "skills").rglob("SKILL.md"))
            if not args.no_prepare:
                prepare_root(args.root, skills)
            workdir = args.root
        with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
            outcomes = list(pool.map(lambda job: run_query(job[0], name, path, description, args.timeout, args.model,
                                                           workdir, args.attempts, args.context == "all", prepare,
                                                           args.profile, args.stop_after_skills), jobs))
        for (query, _), outcome in zip(jobs, outcomes):
            rows[query]["runs"].append(outcome)
        data = {"id": skill_id, "model": args.model, "context": args.context, "profile": args.profile,
                "root": str(args.root) if args.root else None,
                "description": description, "rows": list(rows.values())}
        write_json(result_file, data)
        summary = evaluate(data, args.threshold)["summary"]
        print(f"{skill_id}: {summary['status']}; запросов {summary['queries']}, провалено {summary['failed']}, "
              f"не измерено {summary['unmeasured']}, инфра-сбоев {summary['infra']}", flush=True)

    table: list[dict] = []
    details: dict[str, list[dict]] = {}
    for set_path in sorted((ROOT / "tests" / "skills").glob("*/trigger-set.json")):
        result_file = sets_dir / f"{set_path.parent.name}.json"
        if not result_file.exists():
            continue
        evaluated = evaluate(json.loads(result_file.read_text(encoding="utf-8")), args.threshold)
        table.append(evaluated["summary"])
        details[set_path.parent.name] = evaluated["rows"]
    runs = sum(len(row["runs"]) for data in (json.loads(path.read_text(encoding="utf-8")) for path in sets_dir.glob("*.json"))
               for row in data["rows"])
    summary = {
        "model": args.model, "jobs": args.jobs, "sets": len(table), "queries": sum(row["queries"] for row in table),
        "runs": runs, "failed": sum(row["failed"] for row in table),
        "unmeasured": sum(row["unmeasured"] for row in table), "infra_failures": sum(row["infra"] for row in table),
        "duration_seconds": round(time.time() - started, 1), "table": table, "details": details,
    }
    write_json(args.out / "report.json", summary)
    lines = ["# Триггерные наборы скиллов", "",
             f"Модель: {args.model or 'модель сессии'}; контекст: {'все скиллы дерева' if args.context == 'all' else 'только проверяемый скилл'}; "
             f"наборов: {summary['sets']}; запросов: {summary['queries']}; "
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
