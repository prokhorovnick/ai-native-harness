#!/usr/bin/env python3
"""Проверка структурированных поручений и вердиктов единым контрактом; не runtime-ограничение."""
import argparse
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("contract", ROOT / "skills" / "office" / "office-process" / "scripts" / "contract.py")
contract = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(contract)


def check_task(task: dict) -> list[str]:
    return contract.validate("task", {**task, "_source": "json"})


def check_acceptance(task: dict, result: dict) -> list[str]:
    return contract.validate("verdict", {**result, "_source": "json"}, {**task, "_source": "json"})


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", type=Path)
    parser.add_argument("--result", type=Path)
    args = parser.parse_args()
    task = json.loads(args.task.read_text(encoding="utf-8"))
    errors = check_task(task)
    if args.result:
        errors += check_acceptance(task, json.loads(args.result.read_text(encoding="utf-8")))
    print(json.dumps({"ok": not errors, "errors": errors}, ensure_ascii=False, indent=2))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
