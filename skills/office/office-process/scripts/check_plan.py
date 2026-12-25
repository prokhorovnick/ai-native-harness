#!/usr/bin/env python3
"""Проверка текста плана: маршрут, обязательные поля, шаги с идентификаторами, порядок этапов.

План — текстовая форма единого контракта (`contract.py`). Для маршрутов product и infra этап «Реализация»
не может идти раньше этапа «Проектирование» и обязан ссылаться на решение designer. Это статическая
проверка текста, а не ограничение инструментов агента.

Использование:
    python3 check_plan.py plan.md
    python3 check_plan.py -            # читать stdin
    python3 check_plan.py --text "<текст>"
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from contract import parse_text, validate  # noqa: E402


def check(text: str) -> list[str]:
    return validate("plan", parse_text("plan", text))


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
