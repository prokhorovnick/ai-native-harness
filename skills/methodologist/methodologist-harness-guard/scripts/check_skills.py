#!/usr/bin/env python3
"""Проверка дерева скиллов по манифесту skills/tree.json.

Проверяет: состав и расположение скиллов, бюджеты текста, шаблон описания,
обязательные разделы, ссылки на файлы скилла, контракт шага в ранбуках,
отсутствие секретов, канонические места общих правил и дословные повторы
длинных фраз между файлами.

Это статическая проверка текста. Она не доказывает, что агент следует
правилам, и не ограничивает инструменты.

Использование:
    python3 check_skills.py [--root .] [--json]
Код возврата 0 — ошибок нет, 1 — есть.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

FRONTMATTER = re.compile(r"^---\n(.*?)\n---\n(.*)$", re.S)
BACKTICK_PATH = re.compile(r"`((?:references|scripts)/[\w./-]+)`")
SECRET = re.compile(
    r"(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY|"
    r"(?<![A-Za-z])(?:password|passwd|token|secret|api[_-]?key)\s*[=:]\s*['\"]?(?![$</{\s])[^\s'\"]{8,})",
    re.I,
)
RUNBOOK_LABELS = ["Предусловие", "Команда", "Ожидается", "Проверка", "Если не так", "Повторный запуск"]
SENTENCE_SPLIT = re.compile(r"(?<=[.!?:;])\s+|\n+")
DUPLICATE_MIN_LEN = 80


def load_manifest(root: Path) -> dict:
    return json.loads((root / "skills" / "tree.json").read_text(encoding="utf-8"))


def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    match = FRONTMATTER.match(text)
    if not match:
        return {}, text
    data: dict[str, str] = {}
    for line in match.group(1).splitlines():
        if ":" in line and not line.startswith((" ", "\t", "-")):
            key, _, value = line.partition(":")
            data[key.strip()] = value.strip().strip('"').strip("'")
    return data, match.group(2)


def discover(root: Path) -> dict[str, Path]:
    found: dict[str, Path] = {}
    for skill_md in sorted((root / "skills").rglob("SKILL.md")):
        if any(part.startswith(".") or part == "node_modules" for part in skill_md.parts):
            continue
        found[skill_md.parent.name] = skill_md.parent
    return found


def resolve(manifest: dict, root: Path) -> tuple[dict[str, Path], dict[str, bool], list[str], list[str]]:
    """Каталог каждого скилла манифеста; ошибки и предупреждения переходного состояния.

    Второй результат — множество скиллов, которые ещё лежат в legacy-каталоге.
    """
    errors: list[str] = []
    warnings: list[str] = []
    resolved: dict[str, Path] = {}
    migrating: dict[str, bool] = {}
    for entry in manifest["skills"]:
        target = root / "skills" / entry["domain"] / entry["id"]
        legacy_value = entry.get("legacy")
        legacy_names = legacy_value if isinstance(legacy_value, list) else ([legacy_value] if legacy_value else [])
        legacy = next((root / "skills" / name for name in legacy_names if (root / "skills" / name / "SKILL.md").is_file()), None)
        if (target / "SKILL.md").is_file():
            resolved[entry["id"]] = target
            migrating[entry["id"]] = False
        elif legacy and (legacy / "SKILL.md").is_file():
            resolved[entry["id"]] = legacy
            migrating[entry["id"]] = True
            warnings.append(f"{entry['id']}: ещё не перенесён, действует {legacy.relative_to(root)}")
        elif entry.get("status") == "planned":
            warnings.append(f"{entry['id']}: запланирован, каталога ещё нет")
        else:
            errors.append(f"{entry['id']}: нет каталога скилла")
    return resolved, migrating, errors, warnings


def check_skill(entry: dict, path: Path, budget: dict, migrating: bool) -> list[str]:
    errors: list[str] = []
    text = (path / "SKILL.md").read_text(encoding="utf-8")
    data, body = parse_frontmatter(text)
    label = entry["id"]
    if data.get("name") != label and not migrating:
        errors.append(f"{label}: name во frontmatter «{data.get('name', '')}» не совпадает с каталогом")
    description = data.get("description", "")
    if not description:
        errors.append(f"{label}: нет description")
    else:
        if len(description) > budget["description_chars"]:
            errors.append(f"{label}: description {len(description)} симв. при бюджете {budget['description_chars']}")
        if not description.startswith("Используй"):
            errors.append(f"{label}: description должен начинаться с «Используй, когда …»")
    for section in ("Когда использовать", "Действия"):
        if f"## {section}" not in text:
            errors.append(f"{label}: нет раздела «{section}»")
    lines = len(text.splitlines())
    if lines > budget["skill_lines"]:
        errors.append(f"{label}: {lines} строк при бюджете {budget['skill_lines']}")
    size = len(text.encode("utf-8"))
    if size > budget["skill_bytes"]:
        errors.append(f"{label}: {size} байт при бюджете {budget['skill_bytes']}")
    if not body.strip():
        errors.append(f"{label}: пустое тело")
    for reference in sorted(set(BACKTICK_PATH.findall(text))):
        if not (path / reference).exists():
            errors.append(f"{label}: ссылка на несуществующий файл скилла {reference}")
    if SECRET.search(text):
        errors.append(f"{label}: похожее на секрет значение в SKILL.md")
    return errors


def check_references(path: Path, budget: dict) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    references = path / "references"
    if not references.is_dir():
        return errors, warnings
    for file in sorted(references.rglob("*.md")):
        text = file.read_text(encoding="utf-8")
        rel = file.relative_to(path)
        lines = len(text.splitlines())
        if lines > budget["reference_lines"]:
            warnings.append(f"{path.name}/{rel}: {lines} строк при ориентире {budget['reference_lines']}")
        if SECRET.search(text):
            errors.append(f"{path.name}/{rel}: похожее на секрет значение")
        if "runbooks" in file.parts:
            errors += check_runbook(path.name, rel, text)
    return errors, warnings


def check_runbook(skill: str, rel: Path, text: str) -> list[str]:
    errors: list[str] = []
    blocks = re.split(r"^###\s+Шаг\b", text, flags=re.M)
    if len(blocks) < 2:
        return [f"{skill}/{rel}: в ранбуке нет шагов вида «### Шаг N. …»"]
    for number, block in enumerate(blocks[1:], start=1):
        for label in RUNBOOK_LABELS:
            if not re.search(rf"^\s*[-*]?\s*\*?\*?{label}\*?\*?:", block, re.M):
                errors.append(f"{skill}/{rel}: шаг {number} без поля «{label}»")
    return errors


def instruction_texts(root: Path, resolved: dict[str, Path]) -> list[tuple[str, str]]:
    """Тексты инструкций: скиллы целиком, роли — без frontmatter с правами."""
    items: list[tuple[str, str]] = []
    for path in resolved.values():
        items.append((str((path / "SKILL.md").relative_to(root)), (path / "SKILL.md").read_text(encoding="utf-8")))
        references = path / "references"
        if references.is_dir():
            for file in sorted(references.rglob("*.md")):
                items.append((str(file.relative_to(root)), file.read_text(encoding="utf-8")))
    for role in sorted((root / "agents").glob("*.md")):
        _, body = parse_frontmatter(role.read_text(encoding="utf-8"))
        items.append((str(role.relative_to(root)), body))
    return items


def check_rules(manifest: dict, root: Path, resolved: dict[str, Path]) -> list[str]:
    errors: list[str] = []
    home_paths = {rule["home"]: resolved.get(rule["home"]) for rule in manifest.get("rules", [])}
    for label, text in instruction_texts(root, resolved):
        for rule in manifest.get("rules", []):
            home = home_paths[rule["home"]]
            if home and (label == str((home / "SKILL.md").relative_to(root)) or label.startswith(str(home.relative_to(root)) + "/")):
                continue
            for pattern in rule["forbidden"]:
                match = re.search(pattern, text)
                if match:
                    errors.append(f"{label}: правило «{rule['id']}» продублировано вне {rule['home']}: «{match.group(0)[:40]}»")
    return errors


def check_duplicates(root: Path, resolved: dict[str, Path]) -> list[str]:
    index: dict[str, set[str]] = {}
    for label, text in instruction_texts(root, resolved):
        _, body = parse_frontmatter(text)
        body = re.sub(r"```.*?```", " ", body, flags=re.S)
        for sentence in SENTENCE_SPLIT.split(body):
            normalized = re.sub(r"\s+", " ", re.sub(r"^\s*[-*#\d.)\s]+", "", sentence)).strip().lower()
            if len(normalized) >= DUPLICATE_MIN_LEN:
                index.setdefault(normalized, set()).add(label)
    return [
        f"дословный повтор в {', '.join(sorted(files))}: «{sentence[:70]}»"
        for sentence, files in sorted(index.items())
        if len(files) > 1
    ]


def check_roles(root: Path, budget: dict) -> list[str]:
    errors: list[str] = []
    for role in sorted((root / "agents").glob("*.md")):
        text = role.read_text(encoding="utf-8")
        _, body = parse_frontmatter(text)
        lines = len([line for line in body.splitlines() if line.strip()])
        if lines > budget["role_body_lines"]:
            errors.append(f"{role.name}: тело {lines} строк при бюджете {budget['role_body_lines']}")
    return errors


def check(root: Path) -> tuple[list[str], list[str], dict]:
    manifest = load_manifest(root)
    budget = manifest["budget"]
    errors: list[str] = []
    warnings: list[str] = []
    resolved, migrating, resolve_errors, resolve_warnings = resolve(manifest, root)
    errors += resolve_errors
    warnings += resolve_warnings

    known = {entry["id"] for entry in manifest["skills"]}
    legacy_names: set[str] = set()
    for entry in manifest["skills"]:
        value = entry.get("legacy")
        legacy_names.update(value if isinstance(value, list) else ([value] if value else []))
    retired = set(manifest.get("retired", []))
    for skill_id, path in discover(root).items():
        if skill_id in retired:
            errors.append(f"{skill_id}: выведен из состава, каталог {path.relative_to(root)} нужно удалить")
        elif skill_id not in known and skill_id not in legacy_names:
            errors.append(f"{skill_id}: скилла нет в манифесте ({path.relative_to(root)})")

    for entry in manifest["skills"]:
        path = resolved.get(entry["id"])
        if not path:
            continue
        errors += check_skill(entry, path, budget, migrating[entry["id"]])
        ref_errors, ref_warnings = check_references(path, budget)
        errors += ref_errors
        warnings += ref_warnings

    errors += check_rules(manifest, root, resolved)
    errors += check_duplicates(root, resolved)
    errors += check_roles(root, budget)
    info = {"skills_in_manifest": len(manifest["skills"]), "skills_found": len(discover(root))}
    return errors, warnings, info


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=".", help="корень репозитория харнесса")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    root = Path(args.root).resolve()
    errors, warnings, info = check(root)
    if args.json:
        print(json.dumps({"ok": not errors, "errors": errors, "warnings": warnings, **info}, ensure_ascii=False, indent=2))
    else:
        for warning in warnings:
            print("WARN:", warning)
        if errors:
            print(f"FAIL: нарушений {len(errors)}")
            for error in errors:
                print(" -", error)
        else:
            print(f"OK: дерево скиллов соответствует манифесту ({info['skills_found']} скиллов)")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
