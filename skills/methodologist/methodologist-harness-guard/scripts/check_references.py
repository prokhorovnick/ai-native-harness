#!/usr/bin/env python3
"""Проверка ссылок в скиллах: файлы скилла, междоменные ссылки, скрипты и шаблоны.

Правило разрешения путей (единое для репозитория и установленной копии):
  * `references/…`, `scripts/…`, `templates/…` — от каталога скилла;
  * `<id скилла>/references/…`, `<id скилла>/scripts/…` — от каталога скиллов;
  * `skills/<домен>/<id>/…` — от корня, в котором лежит каталог `skills`
    (репозиторий харнесса или `<проект>/.opencode`);
  * имя файла без каталога (`deploy.md`) — рядом с файлом, затем в `references/` скилла,
    затем в каталоге скилла, затем в `references/` другого скилла, если имя там единственное.

Имена файлов проекта и платформы (например, `knowledge.md`, `plan.md`, `secrets.json`) не проверяются.

Использование:
    python3 check_references.py [--root .] [--installed <каталог проекта>] [--json]
Код возврата 0 — ошибок нет, 1 — есть.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

BACKTICK = re.compile(r"`([^`\n]{1,240})`")
LOCAL = re.compile(r"(?<![\w./-])((?:references|scripts|templates)/[\w./-]+)")
CROSS = re.compile(r"(?<![\w./-])([a-z][a-z0-9-]*/(?:references|scripts|templates)/[\w./-]+)")
ROOTED = re.compile(r"(?<![\w./-])skills/((?:office|pm|design|developer|infra|methodologist)/[a-z0-9-]+/(?:references|scripts|templates)/[\w./-]+)")
BARE = re.compile(r"(?<![\w./-])([\w-]+\.md)\b")
# Файлы проекта, платформы и отчётов: не являются файлами скилла.
# Скрипты репозитория продукта, которые вызывают шаблоны и справочники скилла.
PROJECT_PREFIXES = ("scripts/ci/", "scripts/build-")
# Справочники внешних инструментов, на которые ссылается скилл.
EXTERNAL_FILES = {"connection-and-recovery.md"}
PROJECT_FILES = {
    "knowledge.md", "plan.md", "SKILL.md", "README.md", "NOTICE.md", "LICENSE.txt", "task_list.md",
    "progress.md", "questions.md", "passport.md", "ledger.md", "criteria.md", "deviations.md",
    "solution.md", "enterprise.md", "spec.md", "overview.md", "use-cases.md", "screens.md",
    "elements.md", "api.md", "cli.md", "functions.md", "handlers.md", "calls.md", "models.md",
    "stores.md", "os.md", "services.md", "surfaces.md", "endpoints.md", "nfr.md", "platforms.md",
    "evidence.md", "session.md", "architecture.md", "ui-spec.md", "data-spec.md",
    "function-matrix.md", "tasks.md", "as-is.md", "to-be.md", "registries.md", "method.md",
    "acceptance.md", "report.md", "ORDER.md", "design.md", "project.md", "service.md", "benchmark.md",
    "intent.md", "proposal.md", "specs.md",
}


def clean(candidate: str) -> str:
    return candidate.split()[0].rstrip(".,;:!?)")


def exists(path: Path, candidate: str) -> bool:
    if candidate.endswith("/") or not Path(candidate).suffix:
        return path.is_dir()
    return path.is_file()


def scan_file(path: Path, skill_dir: Path, index: dict[str, Path], base_root: Path, by_name: dict[str, list[Path]]) -> list[dict]:
    errors: list[dict] = []
    rel = path.relative_to(base_root)
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        for span in BACKTICK.findall(line):
            for match in ROOTED.finditer(span):
                candidate = clean(match.group(0))
                if not exists(base_root / candidate, candidate):
                    errors.append({"file": str(rel), "line": number, "value": candidate, "kind": "rooted"})
            for match in CROSS.finditer(span):
                candidate = clean(match.group(0))
                skill_id = candidate.split("/", 1)[0]
                if skill_id not in index:
                    errors.append({"file": str(rel), "line": number, "value": candidate, "kind": "unknown-skill"})
                elif not exists(index[skill_id] / candidate.split("/", 1)[1], candidate):
                    errors.append({"file": str(rel), "line": number, "value": candidate, "kind": "cross"})
            for match in LOCAL.finditer(span):
                candidate = clean(match.group(0))
                if candidate.startswith(PROJECT_PREFIXES):
                    continue
                if not exists(skill_dir / candidate, candidate):
                    errors.append({"file": str(rel), "line": number, "value": candidate, "kind": "local"})
            for match in BARE.finditer(span):
                name = match.group(1)
                if name in PROJECT_FILES or name in EXTERNAL_FILES:
                    continue
                options = [path.parent / name, skill_dir / "references" / name, skill_dir / name]
                if any(option.is_file() for option in options):
                    continue
                others = by_name.get(name, [])
                if len(others) == 1:
                    continue
                errors.append({"file": str(rel), "line": number, "value": name, "kind": "bare"})
    return errors


def check(base_root: Path, skills_root: Path) -> tuple[list[dict], dict]:
    errors: list[dict] = []
    skills = sorted(path.parent for path in skills_root.rglob("SKILL.md") if "node_modules" not in path.parts)
    index = {path.name: path for path in skills}
    by_name: dict[str, list[Path]] = {}
    for skill_dir in skills:
        references = skill_dir / "references"
        if references.is_dir():
            for path in references.rglob("*.md"):
                by_name.setdefault(path.name, []).append(path)
    for skill_dir in skills:
        files = [skill_dir / "SKILL.md"]
        references = skill_dir / "references"
        if references.is_dir():
            files.extend(sorted(references.rglob("*.md")))
        for path in files:
            errors.extend(scan_file(path, skill_dir, index, base_root, by_name))
    info = {"skills": len(skills), "base": str(base_root)}
    return errors, info


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", default=".", help="корень репозитория харнесса")
    parser.add_argument("--installed", default=None, help="каталог проекта с установленной копией `.opencode`")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if args.installed:
        base_root = Path(args.installed).resolve() / ".opencode"
    else:
        base_root = Path(args.root).resolve()
    skills_root = base_root / "skills"
    if not skills_root.is_dir():
        print(f"нет каталога скиллов: {skills_root}", file=sys.stderr)
        return 2
    errors, info = check(base_root, skills_root)
    if args.json:
        print(json.dumps({"ok": not errors, "errors": errors, **info}, ensure_ascii=False, indent=2))
    else:
        for error in errors:
            print(f"{error['file']}:{error['line']}: {error['kind']}: {error['value']}")
        if errors:
            print(f"FAIL: битых ссылок {len(errors)} ({info['skills']} скиллов)")
        else:
            print(f"OK: ссылки в порядке ({info['skills']} скиллов, {info['base']})")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
