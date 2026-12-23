#!/usr/bin/env python3
"""Генерация дерева скиллов и раздела состава в README из skills/tree.json.

Источник правды о составе — манифест. Описания берутся из SKILL.md.
Использование: python3 tests/build_docs.py [--check]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
START = "<!-- skills:start -->"
END = "<!-- skills:end -->"
FRONTMATTER = re.compile(r"^---\n(.*?)\n---\n", re.S)


def description(path: Path) -> str:
    match = FRONTMATTER.match(path.read_text(encoding="utf-8"))
    if not match:
        return ""
    for line in match.group(1).splitlines():
        if line.startswith("description:"):
            return line.split(":", 1)[1].strip().strip('"')
    return ""


def render_tree(manifest: dict) -> str:
    lines = ["# Дерево скиллов", "", "Сгенерировано из `skills/tree.json`. Состав меняется в манифесте.", ""]
    planned: list[str] = []
    for domain, meta in manifest["domains"].items():
        lines.append(f"## {domain} — {meta['purpose']}")
        lines.append("")
        lines.append(f"Роли: {', '.join(meta['roles'])}.")
        lines.append("")
        for entry in manifest["skills"]:
            if entry["domain"] != domain:
                continue
            path = ROOT / "skills" / domain / entry["id"] / "SKILL.md"
            if path.is_file():
                lines.append(f"- `{entry['id']}` — {description(path)}")
            else:
                planned.append(f"- `{entry['id']}` ({domain})")
        lines.append("")
    if planned:
        lines += ["## Запланированы", ""] + planned + [""]
    return "\n".join(lines)


def render_readme_block(manifest: dict) -> str:
    lines: list[str] = []
    for domain, meta in manifest["domains"].items():
        ids = [entry["id"] for entry in manifest["skills"] if entry["domain"] == domain and (ROOT / "skills" / domain / entry["id"] / "SKILL.md").is_file()]
        lines.append(f"- `{domain}-*` — {meta['purpose'].lower()}: {', '.join(f'`{item}`' for item in ids)}.")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="только проверить, что файлы актуальны")
    args = parser.parse_args()
    manifest = json.loads((ROOT / "skills" / "tree.json").read_text(encoding="utf-8"))
    tree = render_tree(manifest)
    readme_path = ROOT / "README.md"
    readme = readme_path.read_text(encoding="utf-8")
    block = f"{START}\n{render_readme_block(manifest)}\n{END}"
    if START in readme and END in readme:
        updated = readme[: readme.index(START)] + block + readme[readme.index(END) + len(END):]
    else:
        updated = readme
    tree_path = ROOT / "skills" / "TREE.md"
    if args.check:
        stale = [str(path.relative_to(ROOT)) for path, text in ((tree_path, tree), (readme_path, updated)) if not path.is_file() or path.read_text(encoding="utf-8") != text]
        print(json.dumps({"ok": not stale, "stale": stale}, ensure_ascii=False))
        return 1 if stale else 0
    tree_path.write_text(tree, encoding="utf-8")
    readme_path.write_text(updated, encoding="utf-8")
    print("обновлены skills/TREE.md и README.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
