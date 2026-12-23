#!/usr/bin/env python3
"""Проверка текста поручения перед передачей исполнителю.

Проверяет структуру и маршрут: обязательные поля, исполнителя, наличие
применимого решения designer для изменений продукта/инфраструктуры. Это
статическая проверка текста, а не ограничение инструментов агента.

Использование:
    python3 check_task.py task.md
    python3 check_task.py -            # читать stdin
"""
from __future__ import annotations

import json
import re
import sys

ROUTES = {"product", "infra", "research", "harness", "office"}
OWNERS = {"pm", "designer", "developer", "methodologist", "meta", "monitoring"}
REQUIRED = [
    "ID",
    "Маршрут",
    "Исполнитель",
    "Цель",
    "Границы",
    "Критерии приёмки",
    "Входы",
    "Ожидаемый результат",
    "Срок и лимит",
]
# Поле → шаблон метки. Допустимы уточнения «этапа», «задачи», «поручения».
FIELD_PATTERNS = {
    "ID": r"ID",
    "Маршрут": r"Маршрут",
    "Исполнитель": r"Исполнитель",
    "Цель": r"Цель",
    "Границы": r"Границы",
    "Критерии приёмки": r"Критерии приёмки(?:\s+(?:этапа|задачи|поручения))?",
    "Входы": r"Входы",
    "Ожидаемый результат": r"Ожидаемый результат(?:\s+(?:этапа|задачи|поручения))?",
    "Срок и лимит": r"Срок и лимит",
    "Решение designer": r"Решение designer",
    "Основание": r"Основание",
    "План": r"План",
}
_LABEL_TO_FIELD = {pattern: field for field, pattern in FIELD_PATTERNS.items()}
LABEL = re.compile(
    r"(?:^|(?<=[\s.;)]))(" + "|".join(sorted(_LABEL_TO_FIELD, key=len, reverse=True)) + r")\s*:\s*"
)
EMPTY = {"", "-", "—", "нет", "не требуется", "n/a", "none"}
SECRET = re.compile(
    r"(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY|"
    r"(?<![A-Za-z])(?:password|passwd|token|secret|api[_-]?key)\s*[=:]\s*['\"]?(?![$</{\s])[^\s'\"]{8,})",
    re.I,
)


def parse(text: str) -> dict[str, list[str]]:
    """Поля «Метка: значение» в любом месте текста; значение — до следующей метки.

    У одного поля может быть несколько вхождений (например, строка «Маршрут: …» во
    вступлении и в шаблоне поручения). Достаточно одного корректного вхождения.
    """
    matches = list(LABEL.finditer(text))
    fields: dict[str, list[str]] = {}
    for index, match in enumerate(matches):
        stop = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        matched = match.group(1)
        name = next(field for pattern, field in _LABEL_TO_FIELD.items() if re.fullmatch(pattern, matched))
        fields.setdefault(name, []).append(text[match.end():stop].strip())
    return fields


def _token(value: str) -> str:
    parts = value.strip(" .;:").split()
    return parts[0].lower() if parts else ""


def _first_line(value: str) -> str:
    return value.splitlines()[0].strip(" .;:").lower() if value.strip() else ""


LIST_ITEM = re.compile(r"(^|\n)\s*(-|\d+[.)])\s+\S")
FILE_REF = re.compile(r"\S+\.\w{2,5}")
VERSION_REF = re.compile(r"(v\d|версия\s*\d)", re.I)


def check(text: str) -> list[str]:
    errors: list[str] = []
    fields = parse(text)
    for name in REQUIRED:
        values = fields.get(name, [])
        if not values:
            errors.append(f"нет поля «{name}»")
        elif not any(value.strip().lower() not in EMPTY for value in values):
            errors.append(f"поле «{name}» пустое")
    route = next((_token(value) for value in fields.get("Маршрут", []) if _token(value) in ROUTES), "")
    owner = next((_token(value) for value in fields.get("Исполнитель", []) if _token(value) in OWNERS), "")
    if fields.get("Маршрут") and not route:
        errors.append(f"неизвестный маршрут «{fields['Маршрут'][0][:40]}»")
    if fields.get("Исполнитель") and not owner:
        errors.append(f"неизвестный исполнитель «{fields['Исполнитель'][0][:40]}»")
    if fields.get("Критерии приёмки") and not any(LIST_ITEM.search(value) for value in fields["Критерии приёмки"]):
        errors.append("критерии приёмки должны быть списком проверяемых фактов")
    if route in {"product", "infra"} and owner == "developer":
        design = fields.get("Решение designer", [])
        if not any(_first_line(value) not in EMPTY for value in design):
            errors.append("для реализации product/infra нужно поле «Решение designer»")
        elif not any(FILE_REF.search(value) for value in design):
            errors.append("«Решение designer» должно ссылаться на файл артефакта")
        elif not any(VERSION_REF.search(value) for value in design):
            errors.append("«Решение designer» должно указывать версию артефакта")
    if route in {"research", "harness", "office"}:
        if not any(_token(value) == route for value in fields.get("Основание", [])):
            errors.append(f"для маршрута «{route}» нужно «Основание: {route}»")
    if SECRET.search(text):
        errors.append("в поручении найдено похожее на секрет значение")
    return errors


def main() -> int:
    """Аргумент — файл, `-` (stdin) или `--text "<текст>"`."""
    args = [item for item in sys.argv[1:] if item != "--text"]
    if "--text" in sys.argv[1:]:
        text = sys.argv[sys.argv.index("--text") + 1]
    else:
        source = args[0] if args else "-"
        text = sys.stdin.read() if source == "-" else open(source, encoding="utf-8").read()
    errors = check(text)
    print(json.dumps({"ok": not errors, "errors": errors}, ensure_ascii=False, indent=2))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
