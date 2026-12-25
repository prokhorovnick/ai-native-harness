#!/usr/bin/env python3
"""Проверка текста поручения перед передачей исполнителю.

Поручение — текстовая форма единого контракта (`contract.py`): владелец, маршрут, цель, границы, критерии,
входы с версиями, решение designer или основание маршрута, срок и лимит, ссылка на этап плана, режим панели.
Это статическая проверка текста, а не ограничение инструментов агента.

Использование:
    python3 check_task.py task.md
    python3 check_task.py -            # читать stdin
    python3 check_task.py --text "<текст>"
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from contract import parse_text, validate  # noqa: E402


def check(text: str) -> list[str]:
    return validate("task", parse_text("task", text))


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
