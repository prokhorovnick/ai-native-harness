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
LABELS = sorted(REQUIRED + ["Решение designer", "Основание", "План"], key=len, reverse=True)
LABEL = re.compile(r"(?:^|(?<=[\s.;)]))(" + "|".join(re.escape(name) for name in LABELS) + r")\s*:\s*")
EMPTY = {"", "-", "—", "нет", "не требуется", "n/a", "none"}
SECRET = re.compile(
    r"(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY|"
    r"(?<![A-Za-z])(?:password|passwd|token|secret|api[_-]?key)\s*[=:]\s*['\"]?(?![$</{\s])[^\s'\"]{8,})",
    re.I,
)


def parse(text: str) -> dict[str, str]:
    """Поля «Метка: значение» в любом месте текста; значение — до следующей метки."""
    matches = list(LABEL.finditer(text))
    fields: dict[str, str] = {}
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        value = text[match.end():end].strip()
        name = match.group(1)
        if name not in fields or len(value) > len(fields[name]):
            fields[name] = value
    return fields


def check(text: str) -> list[str]:
    errors: list[str] = []
    fields = parse(text)
    for name in REQUIRED:
        if name not in fields:
            errors.append(f"нет поля «{name}»")
        elif fields[name].strip().lower() in EMPTY:
            errors.append(f"поле «{name}» пустое")
    route = fields.get("Маршрут", "").strip(" .;:").lower()
    owner = fields.get("Исполнитель", "").strip(" .;:").lower()
    if route and route not in ROUTES:
        errors.append(f"неизвестный маршрут «{route}»")
    if owner and owner not in OWNERS:
        errors.append(f"неизвестный исполнитель «{owner}»")
    criteria = fields.get("Критерии приёмки", "")
    if criteria and not re.search(r"(^|\n)\s*(-|\d+[.)])\s+\S", criteria):
        errors.append("критерии приёмки должны быть списком проверяемых фактов")
    if route in {"product", "infra"} and owner == "developer":
        design = fields.get("Решение designer", "").strip()
        first_line = design.splitlines()[0].strip(" .;:").lower() if design else ""
        if first_line in EMPTY:
            errors.append("для реализации product/infra нужно поле «Решение designer»")
        elif not re.search(r"\S+\.\w{2,5}", design):
            errors.append("«Решение designer» должно ссылаться на файл артефакта")
        elif not re.search(r"(v\d|версия\s*\d)", design, re.I):
            errors.append("«Решение designer» должно указывать версию артефакта")
    if route in {"research", "harness", "office"}:
        basis = fields.get("Основание", "").strip(" .;:").lower()
        if basis != route:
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
