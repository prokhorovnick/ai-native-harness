#!/usr/bin/env python3
"""Проверка текста плана: маршрут, обязательные поля, порядок этапов.

Для маршрутов product и infra этап «Реализация» не может идти раньше этапа
«Проектирование» и обязан ссылаться на решение designer. Это статическая
проверка текста плана, а не ограничение инструментов агента.

Использование:
    python3 check_plan.py plan.md
    python3 check_plan.py -            # читать stdin
"""
from __future__ import annotations

import json
import re
import sys

ROUTES = {"product", "infra", "research", "harness", "office"}
REQUIRED = ["Маршрут", "Цель", "Границы", "Критерии приёмки"]
LABEL = re.compile(r"^([А-Яа-яЁёA-Za-z][А-Яа-яЁёA-Za-z ]*):\s*(.*)$")
STEP = re.compile(r"^\s*-\s\[( |x)\]\s+(.+)$")
SECRET = re.compile(
    r"(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY|"
    r"(?<![A-Za-z])(?:password|passwd|token|secret|api[_-]?key)\s*[=:]\s*['\"]?(?![$</{\s])[^\s'\"]{8,})",
    re.I,
)
EMPTY = {"", "-", "—", "нет", "не требуется", "n/a", "none"}


def parse_fields(text: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    for line in text.splitlines():
        if line.startswith((" ", "\t", "-", "#")):
            continue
        match = LABEL.match(line.rstrip())
        if match:
            fields[match.group(1).strip()] = match.group(2).strip()
    return fields


def parse_steps(text: str) -> list[str]:
    return [match.group(2).strip() for match in (STEP.match(line) for line in text.splitlines()) if match]


def check(text: str) -> list[str]:
    errors: list[str] = []
    fields = parse_fields(text)
    for name in REQUIRED:
        if name not in fields:
            errors.append(f"нет поля «{name}»")
        elif fields[name].lower() in EMPTY:
            errors.append(f"поле «{name}» пустое")
    route = fields.get("Маршрут", "").lower()
    if route and route not in ROUTES:
        errors.append(f"неизвестный маршрут «{route}»")
    if "## Steps" not in text:
        errors.append("нет раздела «## Steps» — панель не увидит шаги")
    steps = parse_steps(text)
    if not steps:
        errors.append("нет шагов вида «- [ ] …»")
    if route in {"product", "infra"}:
        design = [index for index, step in enumerate(steps) if "проектирование" in step.lower()]
        impl = [index for index, step in enumerate(steps) if "реализация" in step.lower()]
        if impl and not design:
            errors.append("есть «Реализация», но нет этапа «Проектирование»")
        elif impl and design and min(impl) < min(design):
            errors.append("«Реализация» стоит раньше «Проектирования»")
        for index in impl:
            if "по решению" not in steps[index].lower():
                errors.append(f"этап реализации без ссылки на решение: «{steps[index][:60]}»")
    elif route in {"research", "harness", "office"}:
        if fields.get("Основание", "").lower() != route:
            errors.append(f"для маршрута «{route}» нужно «Основание: {route}»")
    if SECRET.search(text):
        errors.append("в плане найдено похожее на секрет значение")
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
