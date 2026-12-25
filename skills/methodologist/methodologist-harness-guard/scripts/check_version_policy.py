#!/usr/bin/env python3
"""Проверка политики версий и статусов в постоянных инструкциях.

Инструкция не должна зависеть от версий конкретных установок и результатов отдельных прогонов:
версии определяются проектом, lock-файлами и проверкой совместимости, а факты проверки живут
в отчётах и состоянии среды.

Правила (для `agents/*.md`, `skills/**/SKILL.md`, `skills/**/references/**/*.md`):
  * `version3` — трёхкомпонентная версия без префикса `v` (даты вида `20.12.2026` не считаются);
  * `tool_version` — имя инструмента или платформы с версией из двух и более компонентов;
  * `status_marker` — знаки статуса проверки ✅/📄/📚/❌, кроме строки-легенды;
  * `run_date` — дата прогона в формате `ГГГГ-ММ-ДД` или `ДД.ММ.ГГГГ`.

Не проверяются: `scripts/`, `templates/`, `eval-viewer/`, `LICENSE.txt`, `NOTICE.md`, манифест и
дерево скиллов. Исключения перечислены в `EXCEPTIONS` с причиной.

Проверка текста: она не доказывает, что инструкция верна по существу.

Использование:
    python3 check_version_policy.py [--root .] [--installed <каталог проекта>] [--json]
Код возврата 0 — ошибок нет, 1 — есть.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

VERSION3 = re.compile(r"(?<![\w.])(\d{1,5}\.\d{1,5}\.\d{1,8})(?!\w)(?!\.\d)")
DATE_RU = re.compile(r"^\d{1,2}\.\d{1,2}\.\d{4}$")
TOOLS = (
    "Rust|Node\\.js|NodeJS|Node|Gitea|act_runner|gitea-runner|runner|Xcode|SDK|NDK|JDK|macOS|iOS|Android|"
    "Windows|Debian|Ubuntu|Python|TypeScript|Java|Kotlin|Flutter|Slint|Skia|sccache|Vault|k3s|nginx|Redis|"
    "PostgreSQL|curl|git|OpenCore|Lilu|VirtualSMC|WhateverGreen|VoodooPS2|redroid|Temurin|cargo-apk2|"
    "windows-mcp|Windows-MCP|Timeweb|Serverspace|CloudCore|OpenStack|CLT|Homebrew|Mesa|GRUB|QEMU|XProtect|"
    "build-tools|Command Line Tools"
)
TOOL_VERSION = re.compile(rf"(?i)\b({TOOLS})\s+v?(\d+\.\d+(?:\.\d+)*)\b")
STATUS = re.compile(r"[✅📄📚❌]")
LEGEND = re.compile(r"^\s*(?:[-*]\s*)?(?:\*\*)?Обозначения статуса")
RUN_DATE = re.compile(r"(?<![\w.])(?:20\d\d-\d\d-\d\d|\d{1,2}\.\d{1,2}\.20\d\d)(?!\w)(?!\.\d)")
EXCEPTIONS = {
    # Схемы JSON из upstream-скилла: примеры дат и версий в полях документации.
    "skills/methodologist/methodologist-skill-creator/references/schemas.md": "примеры форматов данных, а не инструкция по версиям",
    "methodologist-skill-creator/references/schemas.md": "примеры форматов данных, а не инструкция по версиям",
}


def instruction_files(base_root: Path, skills_root: Path) -> list[Path]:
    files = sorted((base_root / "agents").glob("*.md")) if (base_root / "agents").is_dir() else []
    for skill_md in sorted(skills_root.rglob("SKILL.md")):
        if "node_modules" in skill_md.parts:
            continue
        files.append(skill_md)
        references = skill_md.parent / "references"
        if references.is_dir():
            files.extend(sorted(references.rglob("*.md")))
    automation = base_root / "automation"
    if automation.is_dir():
        files.extend(sorted(automation.rglob("*.md")))
    return files


def scan(path: Path, base_root: Path) -> list[dict]:
    errors: list[dict] = []
    rel = str(path.relative_to(base_root))
    if rel in EXCEPTIONS or path.name in ("LICENSE.txt", "NOTICE.md"):
        return errors
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        for match in VERSION3.finditer(line):
            if not DATE_RU.match(match.group(1)):
                errors.append({"file": rel, "line": number, "rule": "version3", "value": match.group(1)})
        for match in TOOL_VERSION.finditer(line):
            errors.append({"file": rel, "line": number, "rule": "tool_version", "value": match.group(0)})
        if STATUS.search(line) and not LEGEND.match(line):
            errors.append({"file": rel, "line": number, "rule": "status_marker", "value": STATUS.search(line).group(0)})
        for match in RUN_DATE.finditer(line):
            errors.append({"file": rel, "line": number, "rule": "run_date", "value": match.group(0)})
    return errors


def check(base_root: Path, skills_root: Path) -> tuple[list[dict], dict]:
    errors: list[dict] = []
    files = instruction_files(base_root, skills_root)
    for path in files:
        errors.extend(scan(path, base_root))
    return errors, {"files": len(files)}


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
        for error in errors[:300]:
            print(f"{error['file']}:{error['line']}: {error['rule']}: {error['value']}")
        if errors:
            print(f"FAIL: нарушений {len(errors)} в {info['files']} файлах")
        else:
            print(f"OK: инструкции не зависят от версий установок и статусов прогонов ({info['files']} файлов)")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
