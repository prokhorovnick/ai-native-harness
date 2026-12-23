#!/usr/bin/env python3
"""Сверка фактов при рерайте скиллов: всё проверенное знание сохраняется или явно вычёркивается.

Для каждого скилла манифеста берутся его прежние файлы (поле legacy, ref
репозитория) и текущие. Из прежних файлов извлекаются «факты»: URL, пути к
файлам, sha256, шестнадцатеричные коды, команды и эндпоинты. Каждый факт
должен либо присутствовать в новых файлах скилла, либо быть перечислен в
docs/processes/facts-dropped.md с причиной.

Проверка ловит потерю текста, но не потерю смысла: совпадение строки не
доказывает, что правило осталось верным. Смысловую сверку делает человек.

Использование:
    python3 tests/facts_inventory.py [--ref 80eab79] [--only office,pm] [--json]
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DROPPED = ROOT / "docs" / "processes" / "facts-dropped.md"
TEXT_SUFFIXES = (".md", ".txt", ".puml", ".json", ".yml", ".yaml")

URL = re.compile(r"https?://[^\s`)\"'>]+")
FILE_PATH = re.compile(
    r"(?<![\w~])[\w.-]+(?:/[\w.-]+)*\.(?:json|mjs|py|ps1|puml|plist|service|timer|conf|xml|yml|yaml|aml|iso|wim|jar|html|sh|js|md|txt)\b"
)
STOPLIST = {"SKILL.md", "knowledge.md", "README.md", "opencode.jsonc", "opencode.json"}
SHA256 = re.compile(r"\b[0-9a-f]{64}\b")
HEX_CODE = re.compile(r"\b0x[0-9a-fA-F]{6,}\b")
ENDPOINT = re.compile(r"\b(?:GET|POST|PUT|PATCH|DELETE)\s+/[\w/{}.:-]+")
COMMAND_WORDS = (
    "python3", "python", "node", "npm", "npx", "curl", "ssh", "scp", "git", "docker", "kubectl", "systemctl",
    "launchctl", "sudo", "apt-get", "apt", "pip", "pip3", "uvx", "uv", "opencode", "office-hire", "plantuml",
    "dig", "nc", "jq", "openssl", "xcodebuild", "simctl", "adb", "cargo", "rustup", "brew", "dscl", "defaults",
    "networksetup", "softwareupdate", "startosinstall", "diskutil", "hdiutil", "csrutil", "spctl", "tmutil",
)
BACKTICK = re.compile(r"`([^`\n]{4,200})`")


def git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(ROOT), *args], check=True, capture_output=True, text=True).stdout


def old_files(ref: str, legacy: str) -> list[str]:
    listing = git("ls-tree", "-r", "--name-only", ref, f"skills/{legacy}")
    return [line for line in listing.splitlines()
            if line.endswith(TEXT_SUFFIXES) and "/evals/" not in line and "/tests/" not in line]


def extract(text: str) -> set[str]:
    facts: set[str] = set()
    facts.update(URL.findall(text))
    facts.update(FILE_PATH.findall(text))
    facts.update(SHA256.findall(text))
    facts.update(HEX_CODE.findall(text))
    facts.update(ENDPOINT.findall(text))
    for span in BACKTICK.findall(text):
        stripped = span.strip()
        if stripped.startswith(COMMAND_WORDS) or re.search(r"\s--?[a-zA-Z]", stripped):
            facts.add(stripped)
    return {fact for fact in facts if len(fact) >= 4 and fact not in STOPLIST}


def new_text(domain: str, skill_id: str) -> str:
    path = ROOT / "skills" / domain / skill_id
    if not path.is_dir():
        return ""
    return "\n".join(file.read_text(encoding="utf-8") for file in sorted(path.rglob("*")) if file.is_file() and file.suffix in TEXT_SUFFIXES)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ref", default="80eab79")
    parser.add_argument("--only", default=None, help="домены через запятую")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    manifest = json.loads((ROOT / "skills" / "tree.json").read_text(encoding="utf-8"))
    dropped_text = DROPPED.read_text(encoding="utf-8") if DROPPED.is_file() else ""
    domains = set(args.only.split(",")) if args.only else None

    report: list[dict] = []
    lost_total = 0
    for entry in manifest["skills"]:
        if domains and entry["domain"] not in domains:
            continue
        legacy = entry.get("legacy")
        names = [legacy] if isinstance(legacy, str) else list(legacy or [])
        if not names or not (ROOT / "skills" / entry["domain"] / entry["id"]).is_dir():
            continue
        facts: set[str] = set()
        for name in names:
            for path in old_files(args.ref, name):
                facts |= extract(git("show", f"{args.ref}:{path}"))
        current = new_text(entry["domain"], entry["id"])
        kept = {fact for fact in facts if fact in current}
        dropped = {fact for fact in facts - kept if fact in dropped_text}
        lost = sorted(facts - kept - dropped)
        lost_total += len(lost)
        report.append({"id": entry["id"], "legacy": names, "facts": len(facts), "kept": len(kept),
                       "dropped": len(dropped), "lost": lost})

    if args.json:
        print(json.dumps({"ok": lost_total == 0, "lost_total": lost_total, "skills": report}, ensure_ascii=False, indent=2))
    else:
        for item in report:
            print(f"{item['id']:34s} фактов {item['facts']:4d}  сохранено {item['kept']:4d}  вычеркнуто {item['dropped']:4d}  потеряно {len(item['lost']):4d}")
            for fact in item["lost"][:400]:
                print("    -", fact[:150])
        print(f"Потеряно фактов: {lost_total}")
    return 1 if lost_total else 0


if __name__ == "__main__":
    raise SystemExit(main())
