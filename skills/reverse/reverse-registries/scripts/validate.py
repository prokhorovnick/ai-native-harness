#!/usr/bin/env python3
"""Реестры исследования, покрытие, очередь заданий и пакет передачи.

Проверки каталога исследования `reverse/<задача>/`: обязательный состав реестров
по профилю глубины, схемы колонок, непустые строки, разрешимые источники, ссылки,
доля неизвестного, владение задачами и состав пакета для независимой реализации.
Скрипт не исследует приложение и не заменяет приёмку PM.

Использование:
    python3 scripts/validate.py check <каталог исследования> [--profile L5] [--external хранилище:]
    python3 scripts/validate.py coverage <каталог исследования> [--profile L5] [--min-covered 0.95] [--max-unknown 0.05]
    python3 scripts/validate.py queue <каталог исследования> list
    python3 scripts/validate.py queue <каталог исследования> add --id P-07 [--depends P-05,P-06]
    python3 scripts/validate.py queue <каталог исследования> take --owner <сессия> [--lease-minutes 60] [--max-parallel 2] [--heavy]
    python3 scripts/validate.py queue <каталог исследования> renew --id P-07 --owner <сессия>
    python3 scripts/validate.py queue <каталог исследования> release --id P-07 --owner <сессия> [--state queued|blocked|failed]
    python3 scripts/validate.py queue <каталог исследования> done --id P-07 --owner <сессия>
    python3 scripts/validate.py handoff <каталог исследования>

Код возврата: 0 — без ошибок; 1 — есть ошибки; 2 — неверные аргументы; 3 — нет доступной задачи.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import sys
import tempfile
import time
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
EMPTY = {"", "—", "-", "нет", "n/a", "?"}
DONE_STATUS = {"описана", "описано", "готово", "проверено", "выполнено", "выполнен", "да", "закрыт", "вне профиля"}
QUEUE_STATES = ("queued", "running", "done", "blocked", "failed")
EVIDENCE_TYPES = {"статическое", "наблюдение в рантайме", "перехват сети", "документ цели", "вывод"}
FUNCTION_STATUS = {"описана", "частично", "в очереди", "неизвестна"}
UNKNOWN_STATUS = {"открыт", "закрыт", "вне профиля"}
FORBIDDEN_ASSETS = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".ttf", ".otf", ".woff", ".woff2", ".wav", ".mp3", ".ogg", ".mp4",
                    ".exe", ".dll", ".msi", ".zip", ".tar", ".gz", ".7z", ".bin", ".elf", ".so", ".dylib", ".pdf"}
TEXT_SUFFIXES = {".md", ".json", ".txt", ".csv", ".yaml", ".yml"}
FORBIDDEN_TEXT = re.compile(r"(decompil|disassembl|дизассембл|декомпилир|псевдокод|0x[0-9a-fA-F]{6,})", re.I)
SECRET_TEXT = re.compile(r"(ghp_[A-Za-z0-9]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY|(?i:(?:password|token|api[_-]?key))\s*[=:]\s*\S{8,})")
PLACEHOLDER = re.compile(r"\b(TBD|TODO|FIXME|XXX)\b", re.I)
MARKDOWN_LINK = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
HANDOFF_REQUIRED = ("README.md", "traceability.md", "gaps.md", "independent-review.md")
HANDOFF_SECTIONS = ("functional", "behavior", "ui", "data", "interfaces", "scenarios", "fixtures", "nfr")
MIN_BODY_CHARS = 120

# Обязательные колонки реестра: без них строка не считается описанной.
REQUIRED_COLUMNS = {
    "surfaces": {"Тип", "Название", "Вход", "Состояния", "Переходы", "Граница"},
    "elements": {"Поверхность", "Родитель", "Тип элемента", "Текст", "Состояния", "Действие", "Обработчик"},
    "handlers": {"Поверхность", "Элемент", "Триггер", "Предусловия", "Что делает", "Результат для пользователя", "Ошибки", "Функции"},
    "functions": {"Имя и адрес", "Слой", "Сигнатура", "Вход", "Выход", "Побочные эффекты", "Ошибки", "Вызывающие", "Вызываемые", "Статус"},
    "calls": {"Откуда", "Куда", "Условие", "Аргументы", "Возврат", "Тип связи"},
    "models": {"Сущность", "Поле", "Тип", "Обязательность"},
    "stores": {"Хранилище", "Путь или имя", "Формат", "Что хранит"},
    "endpoints": {"Метод", "Путь", "Назначение", "Авторизация", "Запрос", "Ответ", "Ошибки"},
    "use-cases": {"Название", "Актор", "Предусловие", "Триггер", "Основной поток", "Постусловие", "Поверхности", "Обработчики", "Функции", "Сценарий проверки", "Статус"},
    "nfr": {"Категория", "Требование", "Цель", "Метод проверки", "Результат", "Статус"},
    "platforms": {"Платформа", "Версия", "Заявлена", "Собрана", "Проверена"},
    "evidence": {"Что", "Тип доказательства", "Граница"},
    "modules": {"Название", "Тип", "Путь в поставке", "Назначение"},
    "resources": {"Тип", "Путь или имя", "Формат", "Назначение"},
    "rules": {"Правило", "Условие", "Результат", "Где выполняется"},
    "errors": {"Код или признак", "Условие", "Что видит пользователь", "Восстановление"},
    "unknowns": {"Что неизвестно", "Где искали", "Почему не нашли", "Влияние", "Статус"},
}

# Профиль глубины: реестры, которые обязательны на этом уровне и выше.
PROFILE_LEVELS = {
    "L1": ("modules", "evidence", "unknowns"),
    "L2": ("surfaces", "elements", "handlers", "use-cases"),
    "L3": ("models", "stores", "endpoints", "nfr"),
    "L4": ("functions", "calls", "rules", "errors"),
    "L5": ("resources", "platforms"),
}


def required_registries(profile: str) -> list[str]:
    names: list[str] = []
    for level in ("L1", "L2", "L3", "L4", "L5"):
        names += PROFILE_LEVELS[level]
        if level == profile:
            break
    return names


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
        rows = [row for table in tables for row in table]
        missing = sorted(REQUIRED_COLUMNS[name] - set(rows[0]))
        if missing:
            errors.append(f"{name}.md: нет обязательных колонок: {', '.join(missing)}")
        data[name] = rows
    return data, errors


def id_pattern(name: str) -> re.Pattern[str]:
    prefix, digits = REGISTRIES[name]
    return re.compile(rf"^{re.escape(prefix)}-\d{{{digits}}}$")


def source_resolves(root: Path, value: str, evidence_ids: set[str], external: tuple[str, ...]) -> bool:
    for token in re.split(r"[,\s]+", value.strip()):
        token = token.strip("`;()")
        if not token:
            continue
        if token.startswith(external) if external else False:
            return True
        if ID_TOKEN.fullmatch(token) and token in evidence_ids:
            return True
        if ID_TOKEN.fullmatch(token):
            continue
        if "/" in token or token.endswith((".md", ".json", ".txt", ".png", ".log", ".jsonl")):
            if (root / token).exists():
                return True
    return False


def check(root: Path, profile: str = "L5", external: tuple[str, ...] = ()) -> list[str]:
    data, errors = load_registries(root)
    required = required_registries(profile)
    for name in required:
        if name not in data:
            errors.append(f"нет обязательного реестра {name} (профиль {profile})")
        elif not data[name]:
            errors.append(f"реестр {name} пуст (профиль {profile})")
    known: dict[str, set[str]] = {name: {row.get("ID", "") for row in rows} for name, rows in data.items()}
    evidence_ids = known.get("evidence", set())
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
            if all(value in EMPTY for key_name, value in row.items() if key_name != "ID"):
                errors.append(f"{label}: пустая строка")
            if any(value.strip() == "?" for value in row.values()):
                errors.append(f"{label}: строка со знаком вопроса вместо значения")
            source = row.get("Источник", "")
            if "Источник" in row:
                if source in EMPTY:
                    errors.append(f"{label}: нет источника")
                elif name != "evidence" and not source_resolves(root, source, evidence_ids, external):
                    errors.append(f"{label}: источник не разрешается: {source[:80]}")
            if "Граница" in row and "Неизвестно" in row and UNKNOWN.search(row["Неизвестно"]) and row["Граница"] in EMPTY:
                errors.append(f"{label}: неизвестное без границы поиска")
            if name == "evidence" and row.get("Тип доказательства", "") not in EVIDENCE_TYPES:
                errors.append(f"{label}: тип доказательства не из перечня")
            if name == "functions" and row.get("Статус", "") not in FUNCTION_STATUS:
                errors.append(f"{label}: статус не из перечня")
            if name == "unknowns":
                status = row.get("Статус", "")
                if status not in UNKNOWN_STATUS:
                    errors.append(f"{label}: статус неизвестного не из перечня")
                elif status == "закрыт" and row.get("Чем закрыть", "") in EMPTY:
                    errors.append(f"{label}: закрытое неизвестное без источника закрытия")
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


def coverage(root: Path, min_covered: float, max_unknown: float, profile: str = "L5", external: tuple[str, ...] = ()) -> dict:
    errors = check(root, profile, external)
    data, _ = load_registries(root)
    report: dict[str, dict] = {}
    ok = not errors
    for name, rows in data.items():
        total = len(rows)
        unknown = sum(1 for row in rows if is_unknown(row))
        covered = sum(1 for row in rows if is_covered(row))
        item = {
            "total": total,
            "covered": covered,
            "covered_share": round(covered / total, 4) if total else None,
            "unknown": unknown,
            "unknown_share": round(unknown / total, 4) if total else None,
            "has_status": any("Статус" in row for row in rows),
        }
        if total == 0:
            item["passes"] = False
        else:
            item["passes"] = item["unknown_share"] <= max_unknown and (not item["has_status"] or item["covered_share"] >= min_covered)
        ok = ok and item["passes"]
        report[name] = item
    open_unknowns = [row.get("ID", "") for row in data.get("unknowns", []) if row.get("Статус", "") == "открыт"]
    if open_unknowns:
        ok = False
    return {
        "ok": ok,
        "errors": errors,
        "profile": profile,
        "required": required_registries(profile),
        "open_unknowns": open_unknowns,
        "thresholds": {"min_covered": min_covered, "max_unknown": max_unknown},
        "registries": report,
    }


# ---------------------------------------------------------------- очередь


def queue_path(root: Path) -> Path:
    return root / "queue.json"


def load_queue(root: Path) -> list[dict]:
    path = queue_path(root)
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return data if isinstance(data, list) else []


def with_queue(root: Path, mutate) -> object:
    """Изменение очереди под исключительной блокировкой с атомарной записью.

    Блокируется каталог, а не файл очереди: файл заменяется атомарно (`os.replace`), и процесс, открывший
    прежний файл до замены, держал бы блокировку старого inode и читал устаревшие данные — два процесса
    могли взять одну задачу.
    """
    root.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(root, os.O_RDONLY)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        try:
            raw = queue_path(root).read_text(encoding="utf-8")
        except FileNotFoundError:
            raw = ""
        try:
            tasks = json.loads(raw) if raw.strip() else []
        except ValueError:
            tasks = []
        if not isinstance(tasks, list):
            tasks = []
        try:
            result = mutate(tasks)
        finally:
            # Состояние сохраняется и при отказе: истёкшая аренда и снятый кандидат не теряются.
            handle, temporary = tempfile.mkstemp(dir=root, prefix=".queue-", suffix=".tmp")
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                json.dump(tasks, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, queue_path(root))
        return result
    finally:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
        finally:
            os.close(descriptor)


def moment(value: str | None) -> datetime:
    if not value:
        return datetime.now(timezone.utc)
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def find(tasks: list[dict], ident: str) -> dict:
    for task in tasks:
        if task.get("id") == ident:
            return task
    raise SystemExit(f"задача {ident} не найдена")


def has_cycle(tasks: list[dict]) -> bool:
    graph = {task["id"]: list(task.get("depends_on", [])) for task in tasks}
    state: dict[str, int] = {}

    def visit(node: str) -> bool:
        if state.get(node) == 1:
            return True
        if state.get(node) == 2:
            return False
        state[node] = 1
        for neighbour in graph.get(node, []):
            if neighbour in graph and visit(neighbour):
                return True
        state[node] = 2
        return False

    return any(visit(node) for node in graph)


def queue_command(root: Path, args: argparse.Namespace) -> int:
    now = moment(getattr(args, "now", None))
    action = args.action
    notes: list[str] = []
    outcome: dict = {}

    def read(tasks: list[dict]) -> None:
        notes.extend(expire(tasks, now))
        outcome["tasks"] = tasks

    def add(tasks: list[dict]) -> None:
        if any(task.get("id") == args.id for task in tasks):
            raise SystemExit(f"задача {args.id} уже есть")
        candidate = {"id": args.id, "depends_on": [item for item in (args.depends or "").split(",") if item],
                     "state": "queued", "owner": None, "lease_until": None, "attempts": 0,
                     "max_attempts": args.max_attempts, "heavy": bool(args.heavy), "stale": 0}
        tasks.append(candidate)
        if has_cycle(tasks):
            tasks.pop()
            raise SystemExit("зависимости образуют цикл")
        outcome["task"] = candidate

    def take(tasks: list[dict]) -> None:
        notes.extend(expire(tasks, now))
        running = [task for task in tasks if task.get("state") == "running"]
        if args.max_parallel is not None and len(running) >= args.max_parallel:
            notes.append(f"лимит параллельности {args.max_parallel} исчерпан")
            return
        heavy_running = sum(1 for task in running if task.get("heavy"))
        if args.heavy and args.max_heavy is not None and heavy_running >= args.max_heavy:
            notes.append(f"лимит тяжёлых задач {args.max_heavy} исчерпан")
            return
        done = {task["id"] for task in tasks if task.get("state") == "done"}
        known = {task["id"] for task in tasks}
        for task in tasks:
            if task.get("state") != "queued":
                continue
            if any(dep not in known for dep in task.get("depends_on", [])):
                task["state"] = "blocked"
                task["reason"] = "зависимость не зарегистрирована"
                continue
            if any(dep not in done for dep in task.get("depends_on", [])):
                continue
            if int(task.get("attempts", 0)) >= int(task.get("max_attempts", 3)):
                task["state"] = "failed"
                task["reason"] = "исчерпаны попытки"
                continue
            if bool(task.get("heavy")) and args.max_heavy is not None and heavy_running >= args.max_heavy:
                continue
            task.update(state="running", owner=args.owner,
                        lease_until=(now + timedelta(minutes=args.lease_minutes)).isoformat(),
                        attempts=int(task.get("attempts", 0)) + 1)
            outcome["task"] = task
            return

    def renew(tasks: list[dict]) -> None:
        expire(tasks, now)
        task = find(tasks, args.id)
        if task.get("owner") != args.owner or task.get("state") != "running":
            raise SystemExit(f"задача {args.id} не принадлежит сессии")
        task["lease_until"] = (now + timedelta(minutes=args.lease_minutes)).isoformat()
        outcome["task"] = task

    def finish(state: str | None) -> None:
        def mutate(tasks: list[dict]) -> None:
            expire(tasks, now)
            task = find(tasks, args.id)
            if task.get("owner") != args.owner:
                raise SystemExit(f"задача {args.id} принадлежит другой сессии")
            task.update(state=state or "queued", owner=None, lease_until=None)
            if args.reason:
                task["reason"] = args.reason
            outcome["task"] = task
        return mutate

    handlers = {"list": read, "add": add, "take": take, "renew": renew,
                "release": finish(args.state), "done": finish("done")}
    if action not in handlers:
        return 2
    try:
        with_queue(root, handlers[action])
    except SystemExit as error:
        print(str(error), file=sys.stderr)
        return 2
    print(json.dumps({"task": outcome.get("task"), "tasks": outcome.get("tasks"), "notes": notes}, ensure_ascii=False, indent=2))
    if action == "take" and "task" not in outcome:
        return 3
    return 0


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


# ---------------------------------------------------------------- пакет передачи


def body_text(text: str) -> str:
    lines = [line for line in text.splitlines() if not line.lstrip().startswith(("#", "|---", "```"))]
    return " ".join(line.strip() for line in lines if line.strip())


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
        files = [item for item in directory.iterdir() if item.is_file()] if directory.is_dir() else []
        if not files:
            errors.append(f"раздел {section} пуст или отсутствует")
    review = package / "independent-review.md"
    if review.is_file():
        text = review.read_text(encoding="utf-8", errors="replace")
        if "Пробелы" not in text or len(body_text(text)) < MIN_BODY_CHARS:
            errors.append("independent-review.md: нет раздела «Пробелы» или содержательного текста")
    for item in sorted(package.rglob("*")):
        relative = item.relative_to(package)
        if item.is_symlink():
            errors.append(f"{relative}: символическая ссылка в пакете")
            continue
        if not item.is_file():
            continue
        if item.suffix.lower() in FORBIDDEN_ASSETS:
            errors.append(f"{relative}: двоичный или медиа-ресурс в пакете")
            continue
        if item.suffix.lower() not in TEXT_SUFFIXES:
            errors.append(f"{relative}: неподдерживаемый тип файла в пакете")
            continue
        text = item.read_text(encoding="utf-8", errors="replace")
        if FORBIDDEN_TEXT.search(text):
            errors.append(f"{relative}: похоже на материалы декомпиляции или адреса")
        if SECRET_TEXT.search(text):
            errors.append(f"{relative}: похоже на секрет")
        if PLACEHOLDER.search(text):
            errors.append(f"{relative}: незаполненная пометка")
        if item.suffix.lower() == ".md" and relative.name not in ("gaps.md",) and len(body_text(text)) < MIN_BODY_CHARS:
            errors.append(f"{relative}: содержательного текста меньше {MIN_BODY_CHARS} символов")
        for target in MARKDOWN_LINK.findall(text):
            target = target.strip()
            if target.startswith(("http://", "https://", "file:", "/", "~")) or ".." in target:
                errors.append(f"{relative}: внешняя ссылка или ссылка за пределы пакета: {target[:60]}")
            elif not (package / target.split("#", 1)[0]).exists():
                errors.append(f"{relative}: ссылка не разрешается: {target[:60]}")
    functional = package / "functional" / "requirements.md"
    traceability = package / "traceability.md"
    if functional.is_file() and traceability.is_file():
        requirements = set(re.findall(r"\bFR-\d{2,}\b", functional.read_text(encoding="utf-8")))
        rows = [row for table in parse_tables(traceability.read_text(encoding="utf-8")) for row in table]
        if not rows:
            errors.append("traceability.md: нет таблицы с колонкой ID")
        traced = {token for row in rows for token in re.findall(r"\bFR-\d{2,}\b", " ".join(row.values()))}
        for requirement in sorted(requirements - traced):
            errors.append(f"требование {requirement} не отражено в трассировке")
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
        if name != "handoff":
            sub.add_argument("--profile", choices=sorted(PROFILE_LEVELS), default="L5")
            sub.add_argument("--external", action="append", default=[], help="префикс источника во внешнем хранилище")
        if name == "coverage":
            sub.add_argument("--min-covered", type=float, default=0.95)
            sub.add_argument("--max-unknown", type=float, default=0.05)
    sub = commands.add_parser("queue")
    sub.add_argument("root", type=Path)
    sub.add_argument("action", choices=("list", "add", "take", "renew", "release", "done"))
    sub.add_argument("--id")
    sub.add_argument("--depends")
    sub.add_argument("--owner")
    sub.add_argument("--state", choices=QUEUE_STATES)
    sub.add_argument("--reason")
    sub.add_argument("--lease-minutes", type=int, default=60)
    sub.add_argument("--max-parallel", type=int)
    sub.add_argument("--max-heavy", type=int)
    sub.add_argument("--heavy", action="store_true")
    sub.add_argument("--max-attempts", type=int, default=3)
    sub.add_argument("--now", help="момент времени ISO 8601 для воспроизводимых проверок")
    args = parser.parse_args()
    root = args.root
    if args.command == "check":
        errors = check(root, args.profile, tuple(args.external))
        print(json.dumps({"ok": not errors, "errors": errors}, ensure_ascii=False, indent=2))
        return 1 if errors else 0
    if args.command == "coverage":
        report = coverage(root, args.min_covered, args.max_unknown, args.profile, tuple(args.external))
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["ok"] else 1
    if args.command == "handoff":
        errors = handoff(root)
        print(json.dumps({"ok": not errors, "errors": errors}, ensure_ascii=False, indent=2))
        return 1 if errors else 0
    return queue_command(root, args)


if __name__ == "__main__":
    raise SystemExit(main())
