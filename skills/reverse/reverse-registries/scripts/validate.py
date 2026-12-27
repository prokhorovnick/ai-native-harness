#!/usr/bin/env python3
"""Реестры исследования, покрытие, очередь заданий и пакет передачи.

Проверки текста и данных каталога исследования `reverse/<задача>/`:
связность реестров, источники утверждений, доля неизвестного, владение задачами
и состав пакета для независимой реализации. Скрипт не исследует приложение и
не заменяет приёмку PM.

Использование:
    python3 scripts/validate.py check <каталог исследования>
    python3 scripts/validate.py coverage <каталог исследования> [--min-covered 0.95] [--max-unknown 0.05]
    python3 scripts/validate.py queue <каталог исследования> list
    python3 scripts/validate.py queue <каталог исследования> add --id P-07 [--depends P-05,P-06]
    python3 scripts/validate.py queue <каталог исследования> take --owner <сессия> [--lease-minutes 60] [--max-parallel 2]
    python3 scripts/validate.py queue <каталог исследования> release --id P-07 --owner <сессия> [--state queued|blocked|failed]
    python3 scripts/validate.py queue <каталог исследования> done --id P-07 --owner <сессия>
    python3 scripts/validate.py handoff <каталог исследования>

Код возврата: 0 — без ошибок; 1 — есть ошибки; 2 — неверные аргументы; 3 — нет доступной задачи.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Префикс идентификатора и число цифр в реестре.
REGISTRIES = {
    "surfaces": ("S", 3), "elements": ("E", 4), "handlers": ("H", 4), "functions": ("F", 5),
    "calls": ("C", 5), "models": ("M", 3), "stores": ("ST", 2), "endpoints": ("EP", 3),
    "use-cases": ("UC", 3), "nfr": ("NFR", 3), "platforms": ("PL", 2), "evidence": ("EV", 5),
    "modules": ("MOD", 3), "resources": ("R", 4), "rules": ("BR", 3), "errors": ("ERR", 3),
    "unknowns": ("U", 3),
}
PREFIX_TO_REGISTRY = {prefix: name for name, (prefix, _) in REGISTRIES.items()}
ID_TOKEN = re.compile(r"(?<![A-Za-z0-9])(NFR|ERR|MOD|ST|EP|UC|EV|PL|BR|S|E|H|F|C|M|U|R)-(\d+)\b")
UNKNOWN = re.compile(r"неизв", re.I)
EMPTY = {"", "—", "-", "нет", "n/a"}
DONE_STATUS = {"описана", "описано", "готово", "проверено", "выполнено", "выполнен", "да"}
QUEUE_STATES = ("queued", "running", "done", "blocked", "failed")
EVIDENCE_TYPES = {"статическое", "наблюдение в рантайме", "перехват сети", "документ цели", "вывод"}
FUNCTION_STATUS = {"описана", "частично", "в очереди", "неизвестна"}
FORBIDDEN_ASSETS = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".ttf", ".otf", ".woff", ".woff2", ".wav", ".mp3", ".ogg", ".mp4"}
FORBIDDEN_TEXT = re.compile(r"(decompil|disassembl|дизассембл|декомпилир|псевдокод|0x[0-9a-fA-F]{6,})", re.I)
SECRET_TEXT = re.compile(r"(ghp_[A-Za-z0-9]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY|(?i:(?:password|token|api[_-]?key))\s*[=:]\s*\S{8,})")
HANDOFF_REQUIRED = ("README.md", "traceability.md", "gaps.md")
HANDOFF_SECTIONS = ("functional", "behavior", "ui", "data", "interfaces", "scenarios", "fixtures", "nfr")


def cells(line: str) -> list[str]:
    return [item.strip().strip("`") for item in line.strip().strip("|").split("|")]


def parse_tables(text: str) -> list[list[dict[str, str]]]:
    """Таблицы Markdown с заголовком, содержащим колонку ID."""
    tables: list[list[dict[str, str]]] = []
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index].strip()
        if line.startswith("|") and "ID" in cells(line):
            header = cells(line)
            rows: list[dict[str, str]] = []
            index += 2
            while index < len(lines) and lines[index].strip().startswith("|"):
                values = cells(lines[index])
                rows.append({header[pos]: (values[pos] if pos < len(values) else "") for pos in range(len(header))})
                index += 1
            tables.append(rows)
            continue
        index += 1
    return tables


def load_registries(root: Path) -> tuple[dict[str, list[dict[str, str]]], list[str]]:
    data: dict[str, list[dict[str, str]]] = {}
    errors: list[str] = []
    directory = root / "registries"
    if not directory.is_dir():
        return data, [f"нет каталога реестров: {directory}"]
    for name in sorted(REGISTRIES):
        path = directory / f"{name}.md"
        if not path.is_file():
            continue
        tables = parse_tables(path.read_text(encoding="utf-8"))
        if not tables:
            errors.append(f"{name}.md: нет таблицы с колонкой ID")
            continue
        data[name] = [row for table in tables for row in table]
    return data, errors


def id_pattern(name: str) -> re.Pattern[str]:
    prefix, digits = REGISTRIES[name]
    return re.compile(rf"^{re.escape(prefix)}-\d{{{digits}}}$")


def check(root: Path) -> list[str]:
    data, errors = load_registries(root)
    known: dict[str, set[str]] = {}
    for name, rows in data.items():
        known[name] = {row.get("ID", "") for row in rows}
    for name, rows in data.items():
        pattern = id_pattern(name)
        seen: set[tuple[str, str]] = set()
        for number, row in enumerate(rows, start=1):
            ident = row.get("ID", "")
            label = f"{name}.md, строка {number} ({ident or 'без ID'})"
            if not pattern.match(ident):
                errors.append(f"{label}: идентификатор не по формату {REGISTRIES[name][0]}-{'0' * REGISTRIES[name][1]}")
            key = (ident, row.get("Поле", "")) if name == "models" else (ident, "")
            if key in seen:
                errors.append(f"{label}: идентификатор повторяется")
            seen.add(key)
            if "Источник" in row and row["Источник"] in EMPTY:
                errors.append(f"{label}: нет источника")
            if "Граница" in row and "Неизвестно" in row and UNKNOWN.search(row["Неизвестно"]) and row["Граница"] in EMPTY:
                errors.append(f"{label}: неизвестное без границы поиска")
            if name == "evidence" and row.get("Тип доказательства", "") not in EVIDENCE_TYPES:
                errors.append(f"{label}: тип доказательства не из перечня")
            if name == "functions" and row.get("Статус", "") not in FUNCTION_STATUS:
                errors.append(f"{label}: статус не из перечня")
            for column, value in row.items():
                if column == "ID":
                    continue
                for prefix, digits in ID_TOKEN.findall(value):
                    target = PREFIX_TO_REGISTRY[prefix]
                    if len(digits) != REGISTRIES[target][1]:
                        errors.append(f"{label}: ссылка {prefix}-{digits} не по формату")
                    elif target in known and f"{prefix}-{digits}" not in known[target]:
                        errors.append(f"{label}: ссылка на несуществующий {prefix}-{digits}")
    handlers = known.get("handlers", set())
    if handlers and "use-cases" in data:
        covered = {token for row in data["use-cases"] for token in re.findall(r"H-\d{4}", row.get("Обработчики", ""))}
        for handler in sorted(handlers - covered):
            errors.append(f"обработчик {handler} не покрыт юз-кейсом")
    return errors


def is_unknown(row: dict[str, str]) -> bool:
    status = row.get("Статус", "").lower()
    return bool(UNKNOWN.search(status)) or status in {"в очереди", "частично"} or bool(UNKNOWN.search(row.get("Неизвестно", "")))


def is_covered(row: dict[str, str]) -> bool:
    if "Статус" in row:
        return row["Статус"].strip().lower() in DONE_STATUS
    return row.get("Источник", "x") not in EMPTY and row.get("Неизвестно", "") in EMPTY


def coverage(root: Path, min_covered: float, max_unknown: float) -> dict:
    data, errors = load_registries(root)
    report: dict[str, dict] = {}
    ok = not errors
    for name, rows in data.items():
        total = len(rows)
        unknown = sum(1 for row in rows if is_unknown(row))
        covered = sum(1 for row in rows if is_covered(row))
        item = {
            "total": total,
            "covered": covered,
            "covered_share": round(covered / total, 4) if total else 0.0,
            "unknown": unknown,
            "unknown_share": round(unknown / total, 4) if total else 0.0,
            "has_status": any("Статус" in row for row in rows),
        }
        item["passes"] = item["unknown_share"] <= max_unknown and (not item["has_status"] or item["covered_share"] >= min_covered)
        ok = ok and item["passes"]
        report[name] = item
    return {"ok": ok, "errors": errors, "thresholds": {"min_covered": min_covered, "max_unknown": max_unknown}, "registries": report}


def queue_path(root: Path) -> Path:
    return root / "queue.json"


def load_queue(root: Path) -> list[dict]:
    path = queue_path(root)
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, list) else []


def save_queue(root: Path, tasks: list[dict]) -> None:
    queue_path(root).write_text(json.dumps(tasks, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def moment(value: str | None) -> datetime:
    if not value:
        return datetime.now(timezone.utc)
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def expire(tasks: list[dict], now: datetime) -> list[str]:
    notes: list[str] = []
    for task in tasks:
        if task.get("state") != "running":
            continue
        lease = task.get("lease_until")
        if lease and moment(lease) < now:
            task["state"] = "queued"
            task["owner"] = None
            task["lease_until"] = None
            task["stale"] = int(task.get("stale", 0)) + 1
            notes.append(f"{task['id']}: аренда истекла, задача возвращена в очередь")
    return notes


def find(tasks: list[dict], ident: str) -> dict:
    for task in tasks:
        if task.get("id") == ident:
            return task
    raise SystemExit(f"задача {ident} не найдена")


def queue_command(root: Path, args: argparse.Namespace) -> int:
    tasks = load_queue(root)
    now = moment(getattr(args, "now", None))
    notes = expire(tasks, now)
    action = args.action
    result: object = None
    if action == "add":
        if any(task.get("id") == args.id for task in tasks):
            print(f"задача {args.id} уже есть", file=sys.stderr)
            return 2
        tasks.append({"id": args.id, "depends_on": [item for item in (args.depends or "").split(",") if item],
                      "state": "queued", "owner": None, "lease_until": None, "attempts": 0,
                      "max_attempts": args.max_attempts, "stale": 0})
        result = tasks[-1]
    elif action == "take":
        running = sum(1 for task in tasks if task.get("state") == "running")
        done = {task["id"] for task in tasks if task.get("state") == "done"}
        known = {task["id"] for task in tasks}
        if args.max_parallel is not None and running >= args.max_parallel:
            notes.append(f"лимит параллельности {args.max_parallel} исчерпан")
        else:
            for task in tasks:
                missing = [dep for dep in task.get("depends_on", []) if dep not in done]
                if task.get("state") != "queued" or missing:
                    continue
                if any(dep not in known for dep in task.get("depends_on", [])):
                    task["state"] = "blocked"
                    task["reason"] = "зависимость не зарегистрирована"
                    continue
                if int(task.get("attempts", 0)) >= int(task.get("max_attempts", 3)):
                    task["state"] = "failed"
                    task["reason"] = "исчерпаны попытки"
                    continue
                task.update(state="running", owner=args.owner,
                            lease_until=(now + timedelta(minutes=args.lease_minutes)).isoformat(),
                            attempts=int(task.get("attempts", 0)) + 1)
                result = task
                break
    elif action in ("release", "done"):
        task = find(tasks, args.id)
        if task.get("owner") != args.owner:
            print(f"задача {args.id} принадлежит другой сессии", file=sys.stderr)
            return 2
        if action == "done":
            task.update(state="done", owner=None, lease_until=None)
        else:
            state = args.state or "queued"
            task.update(state=state, owner=None, lease_until=None)
            if args.reason:
                task["reason"] = args.reason
        result = task
    elif action != "list":
        return 2
    save_queue(root, tasks)
    output = {"notes": notes} if action == "list" else {"task": result, "notes": notes}
    print(json.dumps(output, ensure_ascii=False, indent=2))
    if action == "take" and result is None:
        return 3
    return 0


def handoff(root: Path) -> list[str]:
    errors: list[str] = []
    package = root / "handoff"
    if not package.is_dir():
        return [f"нет каталога пакета: {package}"]
    for name in HANDOFF_REQUIRED:
        if not (package / name).is_file():
            errors.append(f"нет обязательного файла {name}")
    for section in HANDOFF_SECTIONS:
        directory = package / section
        if not directory.is_dir() or not any(item.is_file() for item in directory.iterdir()):
            errors.append(f"раздел {section} пуст или отсутствует")
    for item in sorted(package.rglob("*")):
        if not item.is_file():
            continue
        relative = item.relative_to(package)
        if item.suffix.lower() in FORBIDDEN_ASSETS:
            errors.append(f"{relative}: ресурс оригинала в пакете")
        if item.suffix.lower() not in {".md", ".json", ".txt", ".csv", ".yaml", ".yml"}:
            continue
        text = item.read_text(encoding="utf-8", errors="replace")
        if FORBIDDEN_TEXT.search(text):
            errors.append(f"{relative}: похоже на материалы декомпиляции или адреса")
        if SECRET_TEXT.search(text):
            errors.append(f"{relative}: похоже на секрет")
        if relative.name == "traceability.md":
            tables = parse_tables(text)
            rows = [row for table in tables for row in table]
            if not rows:
                errors.append("traceability.md: нет таблицы с колонкой ID")
            for number, row in enumerate(rows, start=1):
                if row.get("Источник", "") in EMPTY or row.get("Статус", "") in EMPTY:
                    errors.append(f"traceability.md, строка {number}: нет источника или статуса")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "coverage", "handoff"):
        sub = commands.add_parser(name)
        sub.add_argument("root", type=Path)
        if name == "coverage":
            sub.add_argument("--min-covered", type=float, default=0.95)
            sub.add_argument("--max-unknown", type=float, default=0.05)
    sub = commands.add_parser("queue")
    sub.add_argument("root", type=Path)
    sub.add_argument("action", choices=("list", "add", "take", "release", "done"))
    sub.add_argument("--id")
    sub.add_argument("--depends")
    sub.add_argument("--owner")
    sub.add_argument("--state", choices=QUEUE_STATES)
    sub.add_argument("--reason")
    sub.add_argument("--lease-minutes", type=int, default=60)
    sub.add_argument("--max-parallel", type=int)
    sub.add_argument("--max-attempts", type=int, default=3)
    sub.add_argument("--now", help="момент времени ISO 8601 для воспроизводимых проверок")
    args = parser.parse_args()
    root = args.root
    if args.command == "check":
        errors = check(root)
        print(json.dumps({"ok": not errors, "errors": errors}, ensure_ascii=False, indent=2))
        return 1 if errors else 0
    if args.command == "coverage":
        report = coverage(root, args.min_covered, args.max_unknown)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["ok"] else 1
    if args.command == "handoff":
        errors = handoff(root)
        print(json.dumps({"ok": not errors, "errors": errors}, ensure_ascii=False, indent=2))
        return 1 if errors else 0
    return queue_command(root, args)


if __name__ == "__main__":
    raise SystemExit(main())
