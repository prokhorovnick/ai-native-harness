#!/usr/bin/env python3
"""Проверка поставки общей CLI.

Правила:
  * скрипты Python в `skills/` и `automation/` используют только стандартную библиотеку, локальные модули
    своего каталога, модули общей CLI из `automation/` и модули, объявленные в `skills/tree.json` →
    `cli.external_modules`;
  * Node-инструменты перечислены в `skills/tree.json` → `cli.node_tools` с причиной: новые общие инструменты
    пишутся на Python, рабочие платформенные Node-инструменты сохраняются;
  * в поставке нет `node_modules` и скомпилированных файлов;
  * shell-скрипты начинаются с shebang и не содержат CRLF;
  * аргументы `os.path.join` и `Path(...) / …` не начинаются с `/`: такой путь теряет корень.

Использование:
    python3 check_cli_supply.py [--root .] [--json]
Код возврата 0 — нарушений нет, 1 — есть.
"""
from __future__ import annotations

import argparse
import ast
import json
import subprocess
import sys
from pathlib import Path

NODE_SUFFIXES = {".mjs", ".js", ".cjs"}
SHELL_SUFFIXES = {".sh", ".bash"}
STDLIB = set(getattr(sys, "stdlib_module_names", ())) | {"__future__"}


def finding(file: str, line: int, rule: str, value: str) -> dict:
    return {"file": file, "line": line, "rule": rule, "value": value}


def imports_of(tree: ast.AST):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name.split(".")[0], node.lineno
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            yield node.module.split(".")[0], node.lineno


def absolute_joins(tree: ast.AST) -> list[tuple[int, str]]:
    """Строковые константы, начинающиеся с `/`, в `os.path.join(…)` и в `Path(…) / …`."""
    problems: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "join"
                and isinstance(node.func.value, ast.Attribute) and node.func.value.attr == "path"):
            for arg in node.args[1:]:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and arg.value.startswith("/"):
                    problems.append((node.lineno, f"os.path.join(…, {arg.value!r})"))
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            for side in (node.left, node.right):
                if isinstance(side, ast.Constant) and isinstance(side.value, str) and side.value.startswith("/"):
                    problems.append((node.lineno, f"Path(…) / {side.value!r}"))
    return problems


def tracked_files(root: Path) -> set[str] | None:
    try:
        proc = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "skills", "automation"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return {name for name in proc.stdout.split("\0") if name}


def check(root: Path) -> tuple[list[dict], dict]:
    errors: list[dict] = []
    manifest, read_error = (None, None)
    try:
        manifest = json.loads((root / "skills" / "tree.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        read_error = str(error)
    if not isinstance(manifest, dict):
        return [finding("skills/tree.json", 0, "manifest", read_error or "манифест недоступен")], {}
    cli = manifest.get("cli") if isinstance(manifest.get("cli"), dict) else {}
    external = {entry.get("path"): set(entry.get("modules", [])) for entry in cli.get("external_modules", [])
                if isinstance(entry, dict)}
    allowed: list[str] = []
    for entry in cli.get("node_tools", []):
        if not isinstance(entry, dict) or not entry.get("path") or not entry.get("why"):
            errors.append(finding("skills/tree.json", 0, "node-declared", "запись node_tools без path или why"))
            continue
        if not (root / entry["path"]).exists():
            errors.append(finding("skills/tree.json", 0, "node-missing", entry["path"]))
        allowed.append(entry["path"].rstrip("/") + "/")
        allowed.append(entry["path"].rstrip("/"))
    if not STDLIB - {"__future__"}:
        errors.append(finding("check_cli_supply.py", 0, "stdlib", "не удалось определить состав стандартной библиотеки"))
    tracked = tracked_files(root)
    for name in sorted(tracked if tracked is not None else ()):
        parts = Path(name).parts
        if "node_modules" in parts:
            errors.append(finding(name, 0, "node-modules", "каталог node_modules в поставке"))
        elif "__pycache__" in parts or name.endswith((".pyc", ".pyo")):
            errors.append(finding(name, 0, "compiled", "скомпилированный файл в поставке"))
    shared = {item.stem for item in (root / "automation").glob("*.py")} if (root / "automation").is_dir() else set()
    counts = {"python": 0, "node": 0, "shell": 0, "other": 0}
    candidates = [path for base in ("skills", "automation") if (root / base).is_dir() for path in sorted((root / base).rglob("*"))]
    for path in candidates:
        if not path.is_file():
            continue
        relative = path.relative_to(root)
        parts = relative.parts
        if any(part in ("__pycache__", "node_modules") for part in parts):
            continue
        name = relative.as_posix()
        if path.suffix == ".py":
            counts["python"] += 1
            try:
                tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
            except SyntaxError as error:
                errors.append(finding(name, error.lineno or 0, "syntax", str(error)))
                continue
            local = {item.stem for item in path.parent.glob("*.py")} | shared
            declared = external.get(name, set())
            for module, line in imports_of(tree):
                if module not in STDLIB and module not in local and module not in declared:
                    errors.append(finding(name, line, "import", module))
            for line, value in absolute_joins(tree):
                errors.append(finding(name, line, "abs-join", value))
        elif path.suffix in NODE_SUFFIXES:
            counts["node"] += 1
            if not any(name == item or (item.endswith("/") and name.startswith(item)) for item in allowed):
                errors.append(finding(name, 0, "node-unlisted", "Node-инструмент не объявлен в cli.node_tools"))
        elif path.suffix in SHELL_SUFFIXES:
            counts["shell"] += 1
            data = path.read_bytes()
            if not data.startswith(b"#!"):
                errors.append(finding(name, 1, "shebang", "shell-скрипт без shebang"))
            if b"\r\n" in data:
                errors.append(finding(name, 0, "crlf", "shell-скрипт с CRLF"))
        else:
            counts["other"] += 1
    info = dict(counts, tracked=len(tracked) if tracked is not None else None)
    return errors, info


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", default=".")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    errors, info = check(Path(args.root).resolve())
    if args.json:
        print(json.dumps({"ok": not errors, "errors": errors, "info": info}, ensure_ascii=False, indent=2))
    elif errors:
        for item in errors:
            print(f"{item['file']}:{item['line']}: {item['rule']}: {item['value']}")
        print(f"FAIL: нарушений {len(errors)} в поставке CLI")
    else:
        print(f"OK: поставка CLI в порядке (Python {info['python']}, Node {info['node']}, shell {info['shell']})")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
