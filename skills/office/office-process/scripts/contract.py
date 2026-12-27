#!/usr/bin/env python3
"""Единый контракт плана, поручения, решения и вердикта: текстовая и JSON-формы.

Один набор полей для текста и JSON: текст разбирается в модель, модель проверяется и может быть отпечатана
в любой форме. Проверки статические: они не ограничивают инструменты агента и не заменяют проверку по существу.

Использование:
    python3 contract.py template task [--route product] [--scale small]
    python3 contract.py check task --file task.md
    python3 contract.py check task --json task.json
    python3 contract.py check verdict --json verdict.json --task task.json
    python3 contract.py to-json task --file task.md
    python3 contract.py to-text task --json task.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

KINDS = ("plan", "task", "solution", "verdict")
KIND_NAMES = {"plan": "плане", "task": "поручении", "solution": "решении", "verdict": "вердикте"}
ROUTES = ("product", "infra", "research", "reverse", "harness", "office")
ROLES = ("pm", "designer", "developer", "methodologist", "meta", "monitoring", "reverse-engineer")
SCALES = ("small", "medium", "large")
STATUSES = ("accepted", "partial", "blocked", "cancelled", "rework")
VERDICTS = ("passed", "failed", "unverified")
CHANGE_ROUTES = ("product", "infra")
EMPTY = {"", "-", "—", "нет", "не требуется", "n/a", "none"}
# Входов у первого поручения нет: «нет» и «отсутствуют» (с пояснением в скобках) означают пустой список, а не артефакт.
EMPTY_INPUTS = EMPTY | {"отсутствуют", "нет входов", "без входов"}
LABELS = {
    "plan": ("Маршрут", "Цель", "Границы", "Критерии приёмки", "Правило остановки", "Основание", "Панель"),
    "task": ("ID", "Маршрут", "Исполнитель", "Масштаб", "Цель", "Границы", "Критерии приёмки", "Входы",
             "Решение designer", "Основание", "Ожидаемый результат", "Срок и лимит", "План", "Панель"),
    "solution": ("ID", "Версия", "Файл", "Автор", "Масштаб", "Применимость", "Устаревает при", "Проверка факта",
                 "Открытые вопросы", "Покрывает критерии"),
    "verdict": ("Поручение", "Статус", "Критерии"),
}
JSON_KEYS = {
    "plan": {"title", "route", "goal", "scope", "criteria", "stop", "basis", "steps", "panel"},
    "task": {"id", "route", "owner", "scale", "goal", "scope", "criteria", "inputs", "design", "basis", "output", "stop", "plan", "panel"},
    "solution": {"id", "revision", "path", "author", "scale", "applicability", "staleWhen", "factCheck", "unresolved", "covers"},
    "verdict": {"taskId", "status", "criteria"},
}
SECRET = re.compile(
    r"(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY|"
    r"(?<![A-Za-z])(?:password|passwd|token|secret|api[_-]?key)\s*[=:]\s*['\"]?(?![$</{\s])[^\s'\"]{8,})",
    re.I,
)
FILE_REF = re.compile(r"\S+\.\w{2,5}")
REVISION_REF = re.compile(r"(?:\bv\d|\br\d|версия\s*\d|\d+(?:\.\d+)+)", re.I)
STEP_ID = re.compile(r"^S\d+$")
LIST_ITEM = re.compile(r"^\s*(-|\d+[.)])\s+(\S.*)$")
LINE_LABEL = re.compile(r"^\s*([А-Яа-яЁёA-Za-z][А-Яа-яЁёA-Za-z ]{1,30}):\s")
# Слова, которыми документ мог бы расширять права. «Правило …» и «Управление …» правами не являются.
RIGHTS_WORDS = re.compile(r"\b(прав(?!ил)[а-я]*|разрешени[а-я]*|permission[а-я]*|tools?|инструмент[а-я]*|shell|sudo|skills?|скилл[а-я]*|доступ[а-я]*)\b", re.I)
STEP_LINE = re.compile(r"^\s*-\s\[( |x)\]\s+(.+)$")


# --- разбор текста ---

def _fields(kind: str, text: str) -> dict[str, list[str]]:
    labels = sorted(LABELS[kind], key=len, reverse=True)
    pattern = re.compile(r"(?:^|(?<=[\s.;)]))(" + "|".join(map(re.escape, labels)) + r")\s*:\s*")
    matches = list(pattern.finditer(text))
    fields: dict[str, list[str]] = {}
    for index, match in enumerate(matches):
        stop = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        fields.setdefault(match.group(1), []).append(text[match.end():stop].strip())
    return fields


def _first(fields: dict[str, list[str]], name: str) -> str:
    values = fields.get(name, [])
    return values[0] if values else ""


def _token(value: str) -> str:
    parts = value.strip(" .;:").split()
    return parts[0].lower() if parts else ""


def _raw_token(value: str) -> str:
    parts = value.strip(" .;:").split()
    return parts[0] if parts else ""


def _require(model: dict, name: str, label: str, errors: list[str]) -> None:
    """Поле обязательно: метка отсутствует или список пуст — «нет поля»; пустая строка — «поле пустое»."""
    if name not in model or (isinstance(model[name], (list, dict)) and not model[name]):
        errors.append(f"нет поля «{label}»")
    elif not _present(model, name):
        errors.append(f"поле «{label}» пустое")


def _line(value: str) -> str:
    return value.splitlines()[0].strip() if value.strip() else ""


def _items(value: str) -> list[str]:
    return [match.group(2).strip() for match in (LIST_ITEM.match(line) for line in value.splitlines()) if match]


def _split_list(value: str) -> list[str]:
    items = _items(value)
    if items:
        return items
    return [part.strip() for part in re.split(r"[,;]\s*", value) if part.strip()]


def _reference(value: str) -> dict:
    # Версия в скобках обязательна; пояснение после неё через тире или двоеточие допустимо.
    match = re.match(r"^(.*?)\s*\(([^)]+)\)\s*(?:[:—–-]\s*.*)?$", value.strip())
    if match:
        return {"path": match.group(1).strip(), "revision": match.group(2).strip()}
    return {"path": value.strip(), "revision": None}


def _stop(value: str) -> dict:
    attempts = re.search(r"(\d+)\s*попыт", value, re.I)
    hours = re.search(r"(\d+(?:[.,]\d+)?)\s*час", value, re.I)
    return {"attempts": int(attempts.group(1)) if attempts else None,
            "hours": float(hours.group(1).replace(",", ".")) if hours else None}


def _plan_ref(value: str) -> dict | None:
    text = value.strip()
    if not text or text.lower() in EMPTY:
        return None
    match = re.match(r"^(\S+)(?:\s*/\s*шаг\s+(\S+))?", text, re.I)
    return {"id": match.group(1), "step": match.group(2)} if match else {"id": text, "step": None}


def _panel(value: str) -> str | None:
    text = value.lower()
    if "недоступ" in text:
        return "unavailable"
    if "доступ" in text:
        return "available"
    return None


def parse_text(kind: str, text: str) -> dict:
    """Текст → модель. Поле присутствует в модели, только если его метка есть в тексте."""
    fields = _fields(kind, text)
    model: dict = {"_source": "text", "_text": text}

    def put(key: str, label: str, value) -> None:
        if label in fields:
            model[key] = value

    if kind == "task":
        put("id", "ID", _raw_token(_first(fields, "ID")))
        put("route", "Маршрут", _token(_first(fields, "Маршрут")))
        put("owner", "Исполнитель", _token(_first(fields, "Исполнитель")))
        put("scale", "Масштаб", _token(_first(fields, "Масштаб")))
        put("goal", "Цель", _line(_first(fields, "Цель")))
        put("scope", "Границы", _split_list(_first(fields, "Границы")))
        put("criteria", "Критерии приёмки", _split_list(_first(fields, "Критерии приёмки")))
        model["_criteria_list"] = bool(_items(_first(fields, "Критерии приёмки")))
        put("inputs", "Входы", [item for item in (_reference(raw) for raw in _items(_first(fields, "Входы")))
                                if str(item.get("path", "")).strip().lower() not in EMPTY_INPUTS])
        design = _line(_first(fields, "Решение designer"))
        if "Решение designer" in fields and design and design.lower() not in EMPTY:
            model["design"] = {**_reference(design), "author": "designer"}
        put("basis", "Основание", _token(_first(fields, "Основание")))
        put("output", "Ожидаемый результат", _line(_first(fields, "Ожидаемый результат")))
        put("stop", "Срок и лимит", _stop(_first(fields, "Срок и лимит")))
        put("plan", "План", _plan_ref(_first(fields, "План")))
        put("panel", "Панель", _panel(_first(fields, "Панель")))
    elif kind == "plan":
        steps = []
        for line in text.splitlines():
            match = STEP_LINE.match(line)
            if not match:
                continue
            body = match.group(2).strip()
            step_id, _, rest = body.partition(" ")
            steps.append({"id": step_id.strip(), "text": rest.strip(), "done": match.group(1) == "x"})
        model["steps"] = steps
        model["_has_steps_section"] = "## Steps" in text
        put("route", "Маршрут", _token(_first(fields, "Маршрут")))
        put("goal", "Цель", _line(_first(fields, "Цель")))
        put("scope", "Границы", _line(_first(fields, "Границы")))
        put("criteria", "Критерии приёмки", _split_list(_first(fields, "Критерии приёмки")))
        put("stop", "Правило остановки", _line(_first(fields, "Правило остановки")))
        put("basis", "Основание", _token(_first(fields, "Основание")))
        put("panel", "Панель", _panel(_first(fields, "Панель")))
        title = next((line[2:].strip() for line in text.splitlines() if line.startswith("# ")), "")
        if title:
            model["title"] = title
    elif kind == "solution":
        put("id", "ID", _raw_token(_first(fields, "ID")))
        put("revision", "Версия", _raw_token(_first(fields, "Версия")))
        put("path", "Файл", _line(_first(fields, "Файл")))
        put("author", "Автор", _token(_first(fields, "Автор")))
        put("scale", "Масштаб", _token(_first(fields, "Масштаб")))
        put("applicability", "Применимость", _line(_first(fields, "Применимость")))
        put("staleWhen", "Устаревает при", _split_list(_first(fields, "Устаревает при")))
        put("factCheck", "Проверка факта", _line(_first(fields, "Проверка факта")))
        put("unresolved", "Открытые вопросы", [item for item in _split_list(_first(fields, "Открытые вопросы")) if item.lower() not in EMPTY])
        put("covers", "Покрывает критерии", _split_list(_first(fields, "Покрывает критерии")))
    else:
        criteria = []
        for item in _items(_first(fields, "Критерии")):
            match = re.match(r"^(.*?)\s*[—-]\s*(\w+)\s*(?:;\s*доказательства:\s*(.*))?$", item)
            if match:
                criteria.append({"criterion": match.group(1).strip(), "verdict": match.group(2).strip().lower(),
                                 "evidence": (match.group(3) or "").strip()})
            else:
                criteria.append({"criterion": item, "verdict": "", "evidence": ""})
        model["criteria"] = criteria
        put("taskId", "Поручение", _raw_token(_first(fields, "Поручение")))
        put("status", "Статус", _token(_first(fields, "Статус")))
    return model


# --- проверка ---

def _present(model: dict, key: str) -> bool:
    value = model.get(key)
    if value is None:
        return False
    if isinstance(value, str):
        return value.strip().lower() not in EMPTY
    if isinstance(value, (list, dict)):
        return bool(value)
    return True


def _text_checks(kind: str, model: dict, errors: list[str]) -> None:
    text = model.get("_text", "")
    if SECRET.search(text):
        errors.append(f"в {KIND_NAMES[kind]} найдено похожее на секрет значение")
    known = set(LABELS[kind])
    for line in text.splitlines():
        match = LINE_LABEL.match(line)
        if match and match.group(1).strip() not in known and RIGHTS_WORDS.search(match.group(1)):
            errors.append(f"документ не может расширять права: «{match.group(1).strip()}»")
    for line in text.splitlines():
        for label in known:
            position = line.find(label + ":")
            if position > 0 and line[position - 1] in " .;":
                errors.append(f"поле не с начала строки: «{label}» — каждое поле отдельной строкой")
                break


def _json_checks(kind: str, model: dict, errors: list[str]) -> None:
    for key in model:
        if not key.startswith("_") and key not in JSON_KEYS[kind]:
            errors.append(f"неизвестное поле «{key}»")


def _validate_task(model: dict, errors: list[str]) -> None:
    for name, label in (("id", "ID"), ("route", "Маршрут"), ("owner", "Исполнитель"), ("goal", "Цель"),
                        ("scope", "Границы"), ("criteria", "Критерии приёмки"), ("output", "Ожидаемый результат"),
                        ("stop", "Срок и лимит")):
        _require(model, name, label, errors)
    route, owner = model.get("route"), model.get("owner")
    if route and route not in ROUTES:
        errors.append(f"неизвестный маршрут «{route}»")
    if owner and owner not in ROLES:
        errors.append(f"неизвестный исполнитель «{owner}»")
    if model.get("scale") and model["scale"] not in SCALES:
        errors.append(f"неизвестный масштаб «{model['scale']}»")
    criteria = model.get("criteria")
    if isinstance(criteria, list):
        if any(not isinstance(item, str) or not item.strip() for item in criteria):
            errors.append("критерии приёмки должны быть проверяемыми фактами")
        if model.get("_source") == "text" and not model.get("_criteria_list"):
            errors.append("критерии приёмки должны быть списком проверяемых фактов")
    elif criteria is not None:
        errors.append("критерии приёмки должны быть списком проверяемых фактов")
    inputs = model.get("inputs")
    if inputs is not None and not isinstance(inputs, list):
        errors.append("входы должны быть списком")
    for item in inputs or []:
        if isinstance(item, dict) and str(item.get("path", "")).strip().lower() in EMPTY_INPUTS:
            continue  # явная пометка «входов нет», а не артефакт без версии
        if not isinstance(item, dict) or not item.get("path"):
            errors.append("вход без файла артефакта")
        elif not item.get("revision") or not REVISION_REF.search(str(item["revision"])):
            errors.append(f"вход «{item['path']}» без версии: укажите версию в скобках")
    stop = model.get("stop")
    if isinstance(stop, dict):
        attempts, hours = stop.get("attempts"), stop.get("hours")
        if not isinstance(attempts, int) or isinstance(attempts, bool) or attempts < 1:
            errors.append("срок и лимит: не указано число попыток")
        if not isinstance(hours, (int, float)) or isinstance(hours, bool) or hours <= 0:
            errors.append("срок и лимит: не указан срок в часах")
    elif stop is not None:
        errors.append("срок и лимит должны содержать попытки и часы")
    design = model.get("design")
    if route in CHANGE_ROUTES and owner == "developer":
        if not isinstance(design, dict):
            errors.append("для реализации product/infra нужно поле «Решение designer»")
        else:
            if design.get("author") != "designer":
                errors.append("решение designer должен подготовить designer")
            if not design.get("path") or not FILE_REF.search(str(design["path"])):
                errors.append("«Решение designer» должно ссылаться на файл артефакта")
            if not design.get("revision") or not REVISION_REF.search(str(design["revision"])):
                errors.append("«Решение designer» должно указывать версию артефакта")
            if design.get("unresolved"):
                errors.append("решение с открытыми вопросами неприменимо")
    elif isinstance(design, dict):
        if design.get("unresolved"):
            errors.append("решение с открытыми вопросами неприменимо")
    if route in ("research", "harness", "office") and model.get("basis") != route:
        errors.append(f"для маршрута «{route}» нужно «Основание: {route}»")
    panel = model.get("panel")
    plan = model.get("plan")
    if panel not in ("available", "unavailable"):
        errors.append("не указан режим панели: «Панель: доступна» или «Панель: недоступна»")
    elif panel == "available":
        if not isinstance(plan, dict) or not plan.get("id") or re.fullmatch(r"<.*>", str(plan["id"])):
            errors.append("нет ссылки на этап: «План: <id> / шаг <S…>»")
        elif plan.get("step") and not STEP_ID.fullmatch(str(plan["step"])):
            errors.append(f"шаг плана указан неверно: «{plan['step']}»")
    elif plan is not None:
        errors.append("панель недоступна: в поле «План» только «нет», без идентификатора и пояснений")
    if model.get("_source") == "text":
        _text_checks("task", model, errors)
    else:
        _json_checks("task", model, errors)
        for item in inputs or []:
            if isinstance(item, dict):
                for key in item:
                    if key not in {"path", "revision"}:
                        errors.append(f"неизвестное поле входа «{key}»")
        if isinstance(stop, dict):
            for key in stop:
                if key not in {"attempts", "hours"}:
                    errors.append(f"неизвестное поле срока «{key}»")
        if isinstance(design, dict):
            for key in design:
                if key not in {"id", "path", "revision", "author", "unresolved"}:
                    errors.append(f"неизвестное поле решения «{key}»")
        if isinstance(plan, dict):
            for key in plan:
                if key not in {"id", "step"}:
                    errors.append(f"неизвестное поле ссылки на план «{key}»")


def _validate_plan(model: dict, errors: list[str]) -> None:
    for name, label in (("route", "Маршрут"), ("goal", "Цель"), ("scope", "Границы"), ("criteria", "Критерии приёмки"),
                        ("stop", "Правило остановки")):
        _require(model, name, label, errors)
    route = model.get("route")
    if route and route not in ROUTES:
        errors.append(f"неизвестный маршрут «{route}»")
    if model.get("_source") == "text" and not model.get("_has_steps_section"):
        errors.append("нет раздела «## Steps» — панель не увидит шаги")
    steps = model.get("steps") or []
    if not steps:
        errors.append("нет шагов вида «- [ ] …»")
    ids = [step.get("id") for step in steps]
    for step in steps:
        if not STEP_ID.fullmatch(str(step.get("id", ""))):
            errors.append(f"шаг без идентификатора «S<номер>»: «{str(step.get('text', ''))[:60]}»")
    if len(ids) != len(set(ids)):
        errors.append("идентификаторы шагов повторяются")
    if route in CHANGE_ROUTES:
        design = [index for index, step in enumerate(steps) if "проектирование" in str(step.get("text", "")).lower()]
        impl = [index for index, step in enumerate(steps) if "реализация" in str(step.get("text", "")).lower()]
        if impl and not design:
            errors.append("есть «Реализация», но нет этапа «Проектирование»")
        elif impl and design and min(impl) < min(design):
            errors.append("«Реализация» стоит раньше «Проектирования»")
        for index in impl:
            if "по решению" not in str(steps[index].get("text", "")).lower():
                errors.append(f"этап реализации без ссылки на решение: «{str(steps[index].get('text', ''))[:60]}»")
    elif route in ("research", "harness", "office") and model.get("basis") != route:
        errors.append(f"для маршрута «{route}» нужно «Основание: {route}»")
    if model.get("panel") not in (None, "available", "unavailable"):
        errors.append("неизвестный режим панели")
    if model.get("_source") == "text":
        _text_checks("plan", model, errors)
    else:
        _json_checks("plan", model, errors)
        for step in steps:
            for key in step:
                if key not in {"id", "text", "done", "verdict"}:
                    errors.append(f"неизвестное поле шага «{key}»")


def _validate_solution(model: dict, errors: list[str]) -> None:
    for name, label in (("id", "ID"), ("revision", "Версия"), ("path", "Файл"), ("author", "Автор"),
                        ("applicability", "Применимость"), ("staleWhen", "Устаревает при"), ("factCheck", "Проверка факта")):
        _require(model, name, label, errors)
    if model.get("author") and model["author"] != "designer":
        errors.append("решение подписывает designer")
    if model.get("path") and not FILE_REF.search(str(model["path"])):
        errors.append("«Файл» должен ссылаться на артефакт")
    if model.get("revision") and not REVISION_REF.search(str(model["revision"])):
        errors.append("«Версия» должна быть указана явно")
    if model.get("scale") and model["scale"] not in SCALES:
        errors.append(f"неизвестный масштаб «{model['scale']}»")
    if model.get("unresolved"):
        errors.append("решение с открытыми вопросами неприменимо")
    if model.get("_source") == "text":
        _text_checks("solution", model, errors)
    else:
        _json_checks("solution", model, errors)


def _validate_verdict(model: dict, errors: list[str], task: dict | None) -> None:
    if not _present(model, "taskId"):
        errors.append("нет поля «Поручение»")
    if model.get("status") not in STATUSES:
        errors.append(f"неизвестный статус «{model.get('status')}»")
    criteria = model.get("criteria")
    if not isinstance(criteria, list):
        errors.append("вердикт должен содержать критерии")
        criteria = []
    names = []
    for item in criteria:
        if not isinstance(item, dict) or not item.get("criterion"):
            errors.append("вердикт без критерия")
            continue
        names.append(item["criterion"])
        if item.get("verdict") not in VERDICTS:
            errors.append(f"неизвестный вердикт критерия «{item['criterion']}»")
        elif item["verdict"] == "passed" and not str(item.get("evidence") or "").strip():
            errors.append(f"критерий «{item['criterion']}» принят без доказательства")
    if len(names) != len(set(names)):
        errors.append("критерии в вердикте повторяются")
    if task is not None:
        if model.get("taskId") != task.get("id"):
            errors.append("вердикт относится к другому поручению")
        expected = set(task.get("criteria") or [])
        if set(names) != expected or len(names) != len(expected):
            errors.append("вердикт должен быть на каждый критерий поручения")
    if model.get("status") == "accepted" and any(item.get("verdict") != "passed" for item in criteria if isinstance(item, dict)):
        errors.append("статус «accepted» при непройденном критерии")
    if model.get("_source") == "text":
        _text_checks("verdict", model, errors)
    else:
        _json_checks("verdict", model, errors)


def validate(kind: str, model: dict, task: dict | None = None) -> list[str]:
    """Проверка модели. `task` — модель поручения для проверки вердикта."""
    if kind not in KINDS:
        return [f"неизвестный вид документа «{kind}»"]
    errors: list[str] = []
    if kind == "task":
        _validate_task(model, errors)
    elif kind == "plan":
        _validate_plan(model, errors)
    elif kind == "solution":
        _validate_solution(model, errors)
    else:
        _validate_verdict(model, errors, task)
    return errors


# --- вывод ---

def _bullets(items: list[str]) -> str:
    return "\n".join(f"- {item}" for item in items) if items else "- <значение>"


def render_text(kind: str, model: dict) -> str:
    """Модель → текст по шаблону."""
    if kind == "task":
        lines = [f"# {model.get('goal') or '<заголовок>'}", f"ID: {model.get('id') or '<id>'}", f"Маршрут: {model.get('route') or '<маршрут>'}",
                 f"Исполнитель: {model.get('owner') or '<роль>'}", f"Масштаб: {model.get('scale') or 'medium'}",
                 f"Цель: {model.get('goal') or '<результат этапа>'}",
                 "Границы: " + ", ".join(model.get("scope") or ["<разрешённые изменения и исключения>"]),
                 "Критерии приёмки:", _bullets(model.get("criteria") or []), "Входы:",
                 _bullets([f"{item.get('path')} ({item.get('revision') or '<версия>'})" for item in model.get("inputs") or []])]
        design = model.get("design")
        if isinstance(design, dict):
            lines.append(f"Решение designer: {design.get('path')} ({design.get('revision') or '<версия>'})")
        if model.get("basis"):
            lines.append(f"Основание: {model['basis']}")
        lines += [f"Ожидаемый результат: {model.get('output') or '<что вернуть>'}"]
        stop = model.get("stop") or {}
        lines.append(f"Срок и лимит: {stop.get('attempts') or '<n>'} попытки, {stop.get('hours') or '<n>'} часа")
        plan = model.get("plan")
        panel = model.get("panel")
        lines.append(f"План: {plan['id'] + (' / шаг ' + plan['step'] if plan.get('step') else '') if isinstance(plan, dict) else 'нет'}")
        lines.append(f"Панель: {'недоступна' if panel == 'unavailable' else 'доступна'}")
        return "\n".join(lines) + "\n"
    if kind == "plan":
        lines = [f"# {model.get('title') or model.get('goal') or '<задача заказчика своими словами>'}", "## Steps"]
        lines += [f"- [{'x' if step.get('done') else ' '}] {step.get('id')} {step.get('text')}" for step in model.get("steps") or []]
        lines += ["", f"Маршрут: {model.get('route') or '<маршрут>'}", f"Цель: {model.get('goal') or '<результат для заказчика>'}",
                  "Границы: " + (model.get("scope") if isinstance(model.get("scope"), str) else ", ".join(model.get("scope") or [])),
                  "Критерии приёмки: " + ", ".join(model.get("criteria") or ["<проверяемые факты>"]),
                  f"Правило остановки: {model.get('stop') or '<попытки и часы>'}"]
        if model.get("basis"):
            lines.append(f"Основание: {model['basis']}")
        if model.get("panel"):
            lines.append(f"Панель: {'недоступна' if model['panel'] == 'unavailable' else 'доступна'}")
        return "\n".join(lines) + "\n"
    if kind == "solution":
        lines = [f"# Решение {model.get('id') or '<id>'}", f"ID: {model.get('id') or '<id>'}", f"Версия: {model.get('revision') or '<версия>'}",
                 f"Файл: {model.get('path') or '<путь к артефакту>'}", f"Автор: {model.get('author') or 'designer'}",
                 f"Масштаб: {model.get('scale') or 'medium'}", f"Применимость: {model.get('applicability') or '<условия применения>'}",
                 "Устаревает при:", _bullets(model.get("staleWhen") or []),
                 f"Проверка факта: {model.get('factCheck') or '<что проверить перед применением>'}",
                 "Открытые вопросы:", _bullets(model.get("unresolved") or ["нет"]),
                 "Покрывает критерии:", _bullets(model.get("covers") or [])]
        return "\n".join(lines) + "\n"
    lines = [f"# Вердикт по поручению {model.get('taskId') or '<id>'}", f"Поручение: {model.get('taskId') or '<id>'}",
             f"Статус: {model.get('status') or '<статус>'}", "Критерии:"]
    lines += [f"- {item.get('criterion')} — {item.get('verdict') or '<вердикт>'}; доказательства: {item.get('evidence') or '<ссылка>'}"
              for item in model.get("criteria") or []]
    return "\n".join(lines) + "\n"


def template(kind: str, route: str = "product", scale: str = "medium") -> dict:
    """Шаблон документа: текст и JSON-модель с пометками `<…>` вместо значений."""
    if kind == "task":
        model = {"id": "<id>", "route": route, "owner": "developer" if route in CHANGE_ROUTES else "<роль>", "scale": scale,
                 "goal": "<результат этапа>", "scope": ["<разрешённые изменения и исключения>"],
                 "criteria": ["<проверяемый факт>"], "inputs": [{"path": "<артефакт>", "revision": "<версия>"}],
                 "output": "<что вернуть>", "stop": {"attempts": 2, "hours": 2}, "plan": {"id": "<id плана>", "step": "S1"},
                 "panel": "available"}
        if route in CHANGE_ROUTES:
            model["design"] = {"path": "<артефакт решения>", "revision": "<версия>", "author": "designer"}
        else:
            model["basis"] = route
    elif kind == "plan":
        steps = [{"id": "S1", "text": "Проектирование: <что> → результат: <артефакт>", "done": False},
                 {"id": "S2", "text": "Реализация: <что> → по решению: <артефакт>", "done": False},
                 {"id": "S3", "text": "Приёмка: <что проверить>", "done": False}]
        if route not in CHANGE_ROUTES:
            steps = [{"id": "S1", "text": "<этап> → результат: <артефакт>", "done": False},
                     {"id": "S2", "text": "Приёмка: <что проверить>", "done": False}]
        model = {"title": "<задача заказчика своими словами>", "route": route, "goal": "<результат для заказчика>",
                 "scope": "<что входит и что не входит>", "criteria": ["<проверяемый факт>"],
                 "stop": "<попытки и часы>", "steps": steps, "panel": "available"}
        if route not in CHANGE_ROUTES:
            model["basis"] = route
    elif kind == "solution":
        model = {"id": "<id>", "revision": "<версия>", "path": "<путь к артефакту>", "author": "designer", "scale": scale,
                 "applicability": "<условия применения>", "staleWhen": ["<изменение версии, окружения или зависимости>"],
                 "factCheck": "<что проверить перед применением>", "unresolved": [], "covers": ["<критерий>"]}
    else:
        model = {"taskId": "<id>", "status": "<accepted|partial|blocked|cancelled|rework>",
                 "criteria": [{"criterion": "<критерий>", "verdict": "<passed|failed|unverified>", "evidence": "<ссылка>"}]}
    return {"kind": kind, "text": render_text(kind, model), "json": model}


def _read(kind: str, source: str | None, text: str | None, data: str | None) -> tuple[dict, str]:
    if data:
        model = json.loads(Path(data).read_text(encoding="utf-8"))
        if not isinstance(model, dict):
            raise SystemExit("JSON-документ должен быть объектом")
        model["_source"] = "json"
        return model, "json"
    content = text if text is not None else (Path(source).read_text(encoding="utf-8") if source else sys.stdin.read())
    return parse_text(kind, content), "text"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("template", "check", "to-json", "to-text"))
    parser.add_argument("kind", choices=KINDS)
    parser.add_argument("--route", default="product", choices=ROUTES)
    parser.add_argument("--scale", default="medium", choices=SCALES)
    parser.add_argument("--file", default=None, help="текстовый файл")
    parser.add_argument("--text", default=None, help="текст документа")
    parser.add_argument("--json", dest="data", default=None, help="JSON-файл")
    parser.add_argument("--task", default=None, help="JSON поручения для проверки вердикта")
    args = parser.parse_args()
    if args.command == "template":
        print(json.dumps(template(args.kind, args.route, args.scale), ensure_ascii=False, indent=2))
        return 0
    try:
        model, source = _read(args.kind, args.file, args.text, args.data)
    except (OSError, json.JSONDecodeError) as error:
        print(json.dumps({"ok": False, "kind": args.kind, "errors": [f"документ не прочитан: {error}"]}, ensure_ascii=False, indent=2))
        return 1
    if args.command == "to-json":
        print(json.dumps({key: value for key, value in model.items() if not key.startswith("_")}, ensure_ascii=False, indent=2))
        return 0
    if args.command == "to-text":
        print(render_text(args.kind, model), end="")
        return 0
    task = None
    if args.task:
        task = json.loads(Path(args.task).read_text(encoding="utf-8"))
        task["_source"] = "json"
    errors = validate(args.kind, model, task)
    print(json.dumps({"ok": not errors, "kind": args.kind, "source": source, "errors": errors,
                      "model": {key: value for key, value in model.items() if not key.startswith("_")}},
                     ensure_ascii=False, indent=2))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
