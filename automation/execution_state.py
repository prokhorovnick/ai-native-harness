#!/usr/bin/env python3
"""Состояние исполнения заказа: модель, проверка, атомарное сохранение, версия и журнал событий.

Состояние — единственный источник сведений о том, где находится заказ и что можно делать дальше.
Оно дополняет артефакты заказа, но не заменяет их: требования, решение и вердикты живут в документах.

Правила:
  * запись атомарна: временный файл и переименование;
  * версия состояния растёт при каждой записи, конкурентное изменение обнаруживается по `revision`;
  * одновременная работа двух управляющих процессов исключается блокировкой файла;
  * каждое изменение попадает в журнал событий рядом с состоянием;
  * невалидное состояние не сохраняется.
"""
from __future__ import annotations

import json
import os
import re
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import execution_graph

SCHEMA = "execution-state/2"
ORDER_STATUSES = ("initializing", "running", "waiting-agent", "waiting-external", "recovering",
                  "verifying", "waiting-customer", "paused-limit", "accepted", "cancelled")
TERMINAL = ("accepted", "cancelled")
ITEM_STATUSES = ("open", "in-progress", "blocked", "done", "cancelled")
BLOCKER_STATUSES = ("open", "resolved")
ASSIGNMENT_STATUSES = ("active", "done", "cancelled")
DECISION_STATUSES = ("pending", "answered")
PHASES = ("researching", "designing", "implementing", "deploying", "testing", "accepting")
DEFAULT_LIMITS = {"attemptsPerHypothesis": 2, "maxHypothesisSeries": 3, "taskHours": 2, "orderHours": None}
LOCK_TIMEOUT = 30.0
STALE_LOCK = 120.0
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


class StateError(RuntimeError):
    """Состояние непригодно к работе: нарушена структура, версия или блокировка."""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_state(order_id: str, phase: str = "researching") -> dict:
    return {"schema": SCHEMA, "orderId": order_id, "revision": 0, "phase": phase, "status": "initializing",
            "planReady": False, "items": [], "blockers": [], "assignments": [], "decisions": [], "grants": [],
            "limits": dict(DEFAULT_LIMITS), "requiresCustomer": False, "nextAction": "",
            "artifacts": {}, "manager": None, "updated": None}


def _string_list(value: object, field: str, problems: list[str], where: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        problems.append(f"{where}: поле {field} — список строк")
        return []
    return list(value)


def validate(state: object) -> list[str]:
    """Структурная проверка состояния: типы, ссылки, уникальность, статусы и отсутствие циклов."""
    problems: list[str] = []
    if not isinstance(state, dict):
        return ["состояние не объект"]
    if state.get("schema") != SCHEMA:
        problems.append(f"неизвестная схема состояния: {state.get('schema')}")
    if not isinstance(state.get("orderId"), str) or not state["orderId"].strip():
        problems.append("orderId: непустая строка")
    if state.get("status") not in ORDER_STATUSES:
        problems.append(f"status: неизвестное значение {state.get('status')}")
    if state.get("phase") not in PHASES:
        problems.append(f"phase: неизвестное значение {state.get('phase')}")
    if not isinstance(state.get("revision"), int) or state["revision"] < 0:
        problems.append("revision: целое от нуля")
    if not isinstance(state.get("planReady"), bool):
        problems.append("planReady: логическое значение")
    limits = state.get("limits")
    if not isinstance(limits, dict):
        problems.append("limits: объект")
    else:
        for key in ("attemptsPerHypothesis", "maxHypothesisSeries"):
            if not isinstance(limits.get(key), int) or limits[key] < 1:
                problems.append(f"limits.{key}: целое от единицы")
    items = state.get("items")
    known: set[str] = set()
    if not isinstance(items, list):
        problems.append("items: список")
        items = []
    for item in items:
        where = "items"
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            problems.append(f"{where}: пункт без строкового id")
            continue
        ident = item["id"]
        where = f"пункт {ident}"
        if not ID_RE.match(ident):
            problems.append(f"{where}: недопустимый идентификатор")
        if ident in known:
            problems.append(f"{where}: дубликат идентификатора")
        known.add(ident)
        if item.get("status") not in ITEM_STATUSES:
            problems.append(f"{where}: неизвестный статус {item.get('status')}")
        if not isinstance(item.get("mandatory"), bool):
            problems.append(f"{where}: mandatory — логическое значение")
        if not isinstance(item.get("owner"), str) or not item["owner"].strip():
            problems.append(f"{where}: owner — непустая строка")
        _string_list(item.get("dependsOn"), "dependsOn", problems, where)
        _string_list(item.get("criteria"), "criteria", problems, where)
        if item.get("status") == "cancelled" and not str(item.get("basis") or "").strip():
            problems.append(f"{where}: отмена пункта требует основания")
        if item.get("mandatory") is False and str(item.get("basis") or "").strip() == "" and item.get("waived"):
            problems.append(f"{where}: снятие обязательности требует основания")
    for item in items:
        if isinstance(item, dict) and isinstance(item.get("id"), str):
            for name in _string_list(item.get("dependsOn"), "dependsOn", [], f"пункт {item['id']}"):
                if name not in known:
                    problems.append(f"пункт {item['id']}: зависимость от неизвестного пункта {name}")
    for chain in execution_graph.cycles([item for item in items if isinstance(item, dict)]):
        problems.append("цикл зависимостей: " + " → ".join(chain))
    blockers = state.get("blockers")
    if not isinstance(blockers, list):
        problems.append("blockers: список")
        blockers = []
    seen_blockers: set[str] = set()
    for entry in blockers:
        if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
            problems.append("blockers: запись без строкового id")
            continue
        where = f"препятствие {entry['id']}"
        if entry["id"] in seen_blockers:
            problems.append(f"{where}: дубликат идентификатора")
        seen_blockers.add(entry["id"])
        if entry.get("item") not in known:
            problems.append(f"{where}: ссылка на неизвестный пункт {entry.get('item')}")
        if not isinstance(entry.get("code"), str) or not entry["code"].strip():
            problems.append(f"{where}: code — непустая строка")
        if entry.get("status") not in BLOCKER_STATUSES:
            problems.append(f"{where}: неизвестный статус {entry.get('status')}")
        series = entry.get("series")
        if not isinstance(series, list) or not series:
            problems.append(f"{where}: series — непустой список")
            continue
        for row in series:
            if not isinstance(row, dict) or not isinstance(row.get("attempts"), int):
                problems.append(f"{where}: series — запись с целым числом попыток")
                continue
            if row.get("attempts", 0) > 0 and not str(row.get("basis") or "").strip() and not str(row.get("hypothesis") or "").strip():
                problems.append(f"{where}: попытка без гипотезы и основания")
    assignments = state.get("assignments")
    if not isinstance(assignments, list):
        problems.append("assignments: список")
        assignments = []
    seen_assignments: set[str] = set()
    for entry in assignments:
        if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
            problems.append("assignments: запись без строкового id")
            continue
        where = f"поручение {entry['id']}"
        if entry["id"] in seen_assignments:
            problems.append(f"{where}: дубликат идентификатора")
        seen_assignments.add(entry["id"])
        if entry.get("item") is not None and entry.get("item") not in known:
            problems.append(f"{where}: ссылка на неизвестный пункт {entry.get('item')}")
        if entry.get("status") not in ASSIGNMENT_STATUSES:
            problems.append(f"{where}: неизвестный статус {entry.get('status')}")
    decisions = state.get("decisions")
    if not isinstance(decisions, list):
        problems.append("decisions: список")
        decisions = []
    for entry in decisions:
        if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
            problems.append("decisions: запись без строкового id")
            continue
        if entry.get("status") not in DECISION_STATUSES:
            problems.append(f"решение {entry['id']}: неизвестный статус {entry.get('status')}")
        if not str(entry.get("question") or "").strip():
            problems.append(f"решение {entry['id']}: нужен вопрос")
        if entry.get("status") == "answered" and not str(entry.get("answer") or "").strip():
            problems.append(f"решение {entry['id']}: ответ без текста")
    grants = state.get("grants")
    if not isinstance(grants, list):
        problems.append("grants: список")
    else:
        for entry in grants:
            if not isinstance(entry, dict) or not str(entry.get("operation") or "").strip():
                problems.append("grants: запись без operation")
                continue
            if not str(entry.get("basis") or "").strip():
                problems.append(f"разрешение {entry.get('operation')}: нужно основание")
    artifacts = state.get("artifacts")
    if artifacts is not None and not isinstance(artifacts, dict):
        problems.append("artifacts: объект")
    return problems


def paths(state_path: str | Path) -> tuple[Path, Path]:
    """Файл состояния и каталог заказа рядом с ним."""
    file = Path(state_path)
    return file, file.parent


def load(state_path: str | Path) -> dict:
    file, _ = paths(state_path)
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise StateError(f"состояние не найдено: {file}") from error
    except (OSError, json.JSONDecodeError) as error:
        raise StateError(f"состояние не прочитано: {error}") from error
    problems = validate(data)
    if problems:
        raise StateError("состояние невалидно: " + "; ".join(problems[:5]))
    return data


def journal(state_path: str | Path, event: dict) -> None:
    """Запись события в журнал рядом с состоянием."""
    _, directory = paths(state_path)
    directory.mkdir(parents=True, exist_ok=True)
    record = {"at": now(), **event}
    with open(directory / "events.jsonl", "a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, ensure_ascii=False) + "\n")


@contextmanager
def locked(state_path: str | Path, timeout: float = LOCK_TIMEOUT):
    """Блокировка файла состояния: одновременная запись двух процессов исключена."""
    file, directory = paths(state_path)
    directory.mkdir(parents=True, exist_ok=True)
    lock = file.with_name(file.name + ".lock")
    deadline = time.monotonic() + timeout
    while True:
        try:
            handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.write(handle, f"{os.getpid()}\n".encode())
            os.close(handle)
            break
        except FileExistsError:
            try:
                age = time.time() - lock.stat().st_mtime
            except OSError:
                age = 0.0
            if age > STALE_LOCK:
                lock.unlink(missing_ok=True)
                continue
            if time.monotonic() >= deadline:
                raise StateError(f"состояние занято другим процессом: {lock}")
            time.sleep(0.2)
    try:
        yield
    finally:
        lock.unlink(missing_ok=True)


def save(state_path: str | Path, state: dict, *, expected_revision: int | None = None,
         event: dict | None = None) -> dict:
    """Атомарное сохранение с проверкой версии, структуры и записью в журнал."""
    file, directory = paths(state_path)
    if expected_revision is not None and state.get("revision") != expected_revision:
        raise StateError(f"конфликт версий: ожидалась {expected_revision}, в состоянии {state.get('revision')}")
    candidate = dict(state)
    candidate["revision"] = int(state.get("revision", 0)) + 1
    candidate["updated"] = now()
    problems = validate(candidate)
    if problems:
        raise StateError("состояние невалидно: " + "; ".join(problems[:5]))
    directory.mkdir(parents=True, exist_ok=True)
    temporary = file.with_name(file.name + ".tmp")
    payload = json.dumps(candidate, ensure_ascii=False, indent=2) + "\n"
    with open(temporary, "w", encoding="utf-8") as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, file)
    journal(file, {"revision": candidate["revision"], "orderId": candidate["orderId"], **(event or {})})
    state.update(candidate)
    return candidate


def checkpoint(state_path: str | Path, state: dict) -> Path:
    """Контрольная точка состояния для восстановления."""
    file, directory = paths(state_path)
    target = directory / "checkpoints"
    target.mkdir(parents=True, exist_ok=True)
    name = f"revision-{int(state.get('revision', 0)):06d}.json"
    (target / name).write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return target / name
