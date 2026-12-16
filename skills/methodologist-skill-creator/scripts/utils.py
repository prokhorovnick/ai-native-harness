#!/usr/bin/env python3
"""Общие утилиты скилла: разбор frontmatter, применение нового описания."""

from __future__ import annotations

import re
from pathlib import Path


def parse_frontmatter(content: str) -> tuple[dict, str]:
    """Разбирает YAML-frontmatter без сторонних библиотек.

    Поддерживает подмножество, которого хватает скиллам харнесса:
    `key: value`, `key: "value"`, блочные скаляры `>` и `|`.
    """
    lines = content.split("\n")
    if not lines or lines[0].strip() != "---":
        return {}, content
    end = None
    for index, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            end = index
            break
    if end is None:
        return {}, content

    data: dict = {}
    block = lines[1:end]
    index = 0
    while index < len(block):
        line = block[index]
        if not line.strip() or line.lstrip().startswith("#"):
            index += 1
            continue
        if ":" not in line:
            index += 1
            continue
        key, _, value = line.partition(":")
        key = key.strip()
        value = value.strip()
        if value in (">", "|", ">-", "|-"):
            chunk: list[str] = []
            index += 1
            while index < len(block) and (block[index].startswith("  ") or block[index].startswith("\t")):
                chunk.append(block[index].strip())
                index += 1
            data[key] = " ".join(part for part in chunk if part).strip()
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        data[key] = value
        index += 1

    body = "\n".join(lines[end + 1:])
    return data, body


def parse_skill_md(skill_path: Path) -> tuple[str, str, str]:
    """Возвращает (name, description, полный текст SKILL.md)."""
    content = (Path(skill_path) / "SKILL.md").read_text(encoding="utf-8")
    data, _ = parse_frontmatter(content)
    name = data.get("name", "")
    description = data.get("description", "")
    return name, description, content


def set_description(skill_md: Path, description: str) -> None:
    """Заменяет description во frontmatter SKILL.md, сохраняя остальное."""
    skill_md = Path(skill_md)
    content = skill_md.read_text(encoding="utf-8")
    lines = content.split("\n")
    if not lines or lines[0].strip() != "---":
        raise ValueError("SKILL.md без frontmatter")
    end = None
    for index, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            end = index
            break
    if end is None:
        raise ValueError("SKILL.md без закрывающего ---")

    quoted = '"' + description.replace('"', "'") + '"'
    new_lines = lines[:1]
    replaced = False
    for line in lines[1:end]:
        if not replaced and re.match(r"^description\s*:", line):
            new_lines.append(f"description: {quoted}")
            replaced = True
            continue
        new_lines.append(line)
    if not replaced:
        new_lines.append(f"description: {quoted}")
    new_lines.extend(lines[end:])
    skill_md.write_text("\n".join(new_lines), encoding="utf-8")
