#!/usr/bin/env python3
"""Сверка ранбуков с исполняемыми скриптами: файл существует, флаги команды известны скрипту.

Для каждого шага ранбука (`references/runbooks/*.md`) из поля «Команда» извлекаются вызовы
`python3 …`, `node …`, `bash …`, `sh …`. Путь к скрипту разрешается по правилам `check_references.py`.
Флаги `--имя` сверяются с `add_argument` (Python) или с текстом скрипта (Node.js, shell).

Проверка текста: она не доказывает, что команда выполнима в среде, и не запускает скрипты.

Использование:
    python3 check_script_contracts.py [--root .] [--installed <каталог проекта>] [--json]
Код возврата 0 — ошибок нет, 1 — есть.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

STEP = re.compile(r"^###\s+Шаг\b", re.M)
COMMAND_FIELD = re.compile(r"^\s*[-*]?\s*\*?\*?Команда\*?\*?:\s*(.+)$", re.M)
INVOKE = re.compile(r"\b(python3|node|bash|sh)\s+([^\s;|&]+\.(?:py|mjs|js|sh))\b")
FLAG = re.compile(r"(?<![\w-])(--[a-z][\w-]*)")
ARGPARSE = re.compile(r"add_argument\(\s*['\"](--[\w-]+)['\"]")
SOURCE_FLAG = re.compile(r"['\"]?(--[a-z][\w-]*)")
LITERAL_FLAG = re.compile(r"['\"](--[a-z][\w-]*)['\"]")


def resolve(script: str, skill_dir: Path, index: dict[str, Path], base_root: Path) -> Path | None:
    if "<" in script or script.startswith(("/", "~")):
        return None
    if script.startswith("skills/"):
        return base_root / script
    if script.startswith(("scripts/", "references/", "templates/")):
        return skill_dir / script
    head = script.split("/", 1)[0]
    if head in index and "/" in script:
        return index[head] / script.split("/", 1)[1]
    return skill_dir / script


def known_flags(path: Path) -> set[str] | None:
    try:
        source = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None
    if path.suffix == ".py":
        # Флаги задаются и напрямую, и циклом по кортежу имён, и вручную через sys.argv.
        return set(ARGPARSE.findall(source)) | set(LITERAL_FLAG.findall(source))
    return set(SOURCE_FLAG.findall(source))


def check(base_root: Path, skills_root: Path) -> tuple[list[dict], dict]:
    errors: list[dict] = []
    skills = sorted(path.parent for path in skills_root.rglob("SKILL.md") if "node_modules" not in path.parts)
    index = {path.name: path for path in skills}
    runbooks = 0
    commands = 0
    for skill_dir in skills:
        runbook_dir = skill_dir / "references" / "runbooks"
        if not runbook_dir.is_dir():
            continue
        for runbook in sorted(runbook_dir.glob("*.md")):
            runbooks += 1
            text = runbook.read_text(encoding="utf-8")
            rel = str(runbook.relative_to(base_root))
            for block in STEP.split(text)[1:]:
                for command in COMMAND_FIELD.findall(block):
                    commands += 1
                    for match in INVOKE.finditer(command):
                        script = match.group(2)
                        path = resolve(script, skill_dir, index, base_root)
                        if path is None:
                            continue
                        if not path.is_file():
                            errors.append({"file": rel, "value": script, "kind": "missing-script"})
                            continue
                        flags = set(FLAG.findall(command[match.end():]))
                        if not flags:
                            continue
                        allowed = known_flags(path)
                        if allowed is None:
                            continue
                        unknown = sorted(flags - allowed - {"--help"})
                        if unknown:
                            errors.append({"file": rel, "value": f"{script}: {', '.join(unknown)}", "kind": "unknown-flag"})
    info = {"runbooks": runbooks, "commands": commands}
    return errors, info


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", default=".")
    parser.add_argument("--installed", default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    base_root = (Path(args.installed).resolve() / ".opencode") if args.installed else Path(args.root).resolve()
    skills_root = base_root / "skills"
    if not skills_root.is_dir():
        print(f"нет каталога скиллов: {skills_root}", file=sys.stderr)
        return 2
    errors, info = check(base_root, skills_root)
    if args.json:
        print(json.dumps({"ok": not errors, "errors": errors, **info}, ensure_ascii=False, indent=2))
    else:
        for error in errors:
            print(f"{error['file']}: {error['kind']}: {error['value']}")
        if errors:
            print(f"FAIL: расхождений {len(errors)} (ранбуков {info['runbooks']}, команд {info['commands']})")
        else:
            print(f"OK: ранбуки согласованы со скриптами (ранбуков {info['runbooks']}, команд {info['commands']})")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
