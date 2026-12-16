#!/usr/bin/env python3
"""Проверка скилла харнесса: frontmatter, имя, разделы, ссылки на файлы.

Только стандартная библиотека: в образе офиса нет PyYAML.

Использование:
    python3 scripts/quick_validate.py skills/methodologist-skill-creator
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from utils import parse_frontmatter  # noqa: E402

REQUIRED_SECTIONS = ("Когда использовать", "Действия")
RECOMMENDED_SECTIONS = ("Когда не использовать", "Правила", "Ограничения")
DESCRIPTION_LIMIT = 1024
FILE_REF = re.compile(r"`([\w./-]+\.(?:md|py|html|json|txt))`")
RUNTIME_ARTIFACTS = {
    "benchmark.json",
    "benchmark.md",
    "grading.json",
    "timing.json",
    "run.json",
    "feedback.json",
    "evals.json",
    "eval_metadata.json",
    "comparison.json",
    "results.json",
}


def validate(skill_path: Path) -> tuple[list[str], list[str]]:
    """Возвращает (ошибки, предупреждения)."""
    errors: list[str] = []
    warnings: list[str] = []

    skill_path = Path(skill_path).expanduser().resolve()
    skill_md = skill_path / "SKILL.md"
    if not skill_md.exists():
        return [f"нет файла {skill_md}"], []
    if not skill_path.is_dir():
        return [f"{skill_path} — не каталог"], []

    content = skill_md.read_text(encoding="utf-8")
    if not content.strip():
        return [f"{skill_md} пуст"], []

    data, body = parse_frontmatter(content)
    if not data:
        errors.append("нет frontmatter (--- … ---) или он не разобран")
    else:
        name = data.get("name", "")
        description = data.get("description", "")
        if not name:
            errors.append("в frontmatter нет name")
        elif name != skill_path.name:
            errors.append(f"name ({name}) не совпадает с каталогом ({skill_path.name})")
        if not description:
            errors.append("в frontmatter нет description")
        elif len(description) > DESCRIPTION_LIMIT:
            warnings.append(
                f"description длиннее {DESCRIPTION_LIMIT} символов ({len(description)}) — попадёт в контекст каждого запроса"
            )

    for section in REQUIRED_SECTIONS:
        if f"## {section}" not in content and f"### {section}" not in content:
            errors.append(f"нет раздела «{section}»")
    for section in RECOMMENDED_SECTIONS:
        if f"## {section}" not in content and f"### {section}" not in content:
            warnings.append(f"нет раздела «{section}»")

    for reference in sorted(set(FILE_REF.findall(content))):
        if reference.startswith(("http", "/")):
            continue
        name = reference.rsplit("/", 1)[-1]
        if name in RUNTIME_ARTIFACTS:
            # Артефакты прогона: evals.json, grading.json, benchmark.json, timing.json, feedback.json
            continue
        internal = any(reference.startswith(prefix) for prefix in ("scripts/", "references/", "eval-viewer/", "assets/"))
        if internal:
            if not (skill_path / reference).exists():
                errors.append(f"ссылка на несуществующий файл скилла: {reference}")
            continue
        # Файл вне скилла (артефакт проекта, каталог прогона) — ищем рядом и внутри скилла
        found = (
            (skill_path / name).exists()
            or (skill_path.parent / reference).exists()
            or Path(reference).exists()
            or any(skill_path.rglob(name))
        )
        if not found:
            warnings.append(f"файл не найден рядом со скиллом: {reference}")

    if not body.strip():
        errors.append("тело SKILL.md пустое")

    return errors, warnings


def main() -> int:
    parser = argparse.ArgumentParser(description="Проверка скилла")
    parser.add_argument("skill_path", help="Каталог скилла")
    args = parser.parse_args()

    errors, warnings = validate(Path(args.skill_path))
    for warning in warnings:
        print(f"~ {warning}")
    for error in errors:
        print(f"! {error}")
    if errors:
        print(f"\nПроверка не пройдена: ошибок {len(errors)}, предупреждений {len(warnings)}")
        return 1
    print(f"Проверка пройдена: предупреждений {len(warnings)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
