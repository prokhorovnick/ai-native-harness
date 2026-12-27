#!/usr/bin/env python3
"""Генерация блока прав инструментов в файлах ролей по манифесту `skills/tree.json`.

Переписываются правила инструментов (скиллы, делегирование, `execute`, сессии и офисные инструменты)
и правила защиты файлов харнесса от правки командами оболочки. Остальные правила, описание, режим,
шаги и тело роли сохраняются без изменений, дубли правил удаляются. Повторный запуск не меняет файлы.

Использование: python3 tests/build_roles.py [--check]
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AGENTS = ROOT / "agents"
FRONTMATTER = re.compile(r"^---\n(.*?)\n---\n(.*)$", re.S)
HEAD_KEYS = ("description", "mode", "steps")
TOOL_ACTIONS = ("skill", "subagent", "execute", "openchamber")


def is_tool_rule(action: str) -> bool:
    return action in TOOL_ACTIONS or action.startswith(("opencode_session_", "openchamber_"))


# Вектор записи в команде оболочки, затем путь харнесса: шаблон `*<вектор><путь>*`.
WRITE_VECTORS = (
    ">*", "tee *", "cp *", "mv *", "rm *", "install *", "rsync *", "ln *", "patch *", "truncate *",
    "sed -i*", "perl -i*", "dd *of=*", "python*-c*", "node -e*", "bash -c*", "sh -c*",
    "git*checkout*", "git*restore*", "git*apply*", "git rm*", "git mv*",
)
HARNESS_PATHS = ("agents/", "skills/", "automation/", ".opencode/", "opencode.jsonc")
HARNESS_DIRS = ("agents", "skills", "automation", ".opencode")
DIR_VECTORS = ("rm *", "mv *")


def harness_write_rules() -> list[dict]:
    """Запрет правки файлов харнесса командами оболочки.

    Правила `edit` запрещают ролям править файлы харнесса, а команды оболочки их не касались:
    `echo > .opencode/agents/pm.md`, `cp`, `sed -i`, `python3 -c`, `git checkout` обходили запрет.
    Запуск скриптов харнесса (`python3 …/skills/…/scripts/x.py`) под шаблоны не попадает.
    """
    rules = [{"action": "shell", "resource": f"*{vector}{path}*", "effect": "deny"}
             for path in HARNESS_PATHS for vector in WRITE_VECTORS]
    rules += [{"action": "shell", "resource": f"*{vector}{path}*", "effect": "deny"}
              for path in HARNESS_DIRS for vector in DIR_VECTORS]
    return rules


HARNESS_WRITE_PATTERNS = {rule["resource"] for rule in harness_write_rules()}


def is_generated(rule: dict) -> bool:
    return is_tool_rule(rule["action"]) or (
        rule["action"] == "shell" and rule.get("effect") == "deny" and rule.get("resource") in HARNESS_WRITE_PATTERNS)


def parse(text: str) -> tuple[list[str], list[dict], str]:
    match = FRONTMATTER.match(text)
    if not match:
        raise SystemExit("нет frontmatter")
    head: list[str] = []
    rules: list[dict] = []
    current: dict | None = None
    for line in match.group(1).splitlines():
        stripped = line.strip()
        if stripped.startswith("- action:"):
            if current:
                rules.append(current)
            current = {"action": json.loads(stripped.split(":", 1)[1].strip())}
        elif current is not None and ":" in stripped:
            key, _, value = stripped.partition(":")
            if key.strip() in ("resource", "effect"):
                current[key.strip()] = json.loads(value.strip()) if key.strip() == "resource" else value.strip()
        elif current is None:
            head.append(line)
    if current:
        rules.append(current)
    head = [line for line in head if line.split(":", 1)[0].strip() in HEAD_KEYS]
    return head, rules, match.group(2)


def tool_rules(role: str, manifest: dict) -> list[dict]:
    tools = manifest.get("tools", {})
    domains = manifest["domains"]
    rules: list[dict] = []
    allowed_subagents = tools.get("subagent_allowed", {}).get(role, [])
    rules.append({"action": "subagent", "resource": "*", "effect": "deny"})
    rules += [{"action": "subagent", "resource": name, "effect": "allow"} for name in allowed_subagents]
    if manifest.get("skill_access", {}).get(role) == "*":
        rules.append({"action": "skill", "resource": "*", "effect": "allow"})
    else:
        rules.append({"action": "skill", "resource": "*", "effect": "deny"})
        rules += [{"action": "skill", "resource": f"{domain}-*", "effect": "allow"}
                  for domain, meta in domains.items() if role in meta["roles"]]
    if role in tools.get("execute_denied", []):
        rules.append({"action": "execute", "resource": "*", "effect": "deny"})
    rules.append({"action": "opencode_session_*", "resource": "*",
                  "effect": "allow" if role in tools.get("session_allowed", []) else "deny"})
    rules.append({"action": "openchamber_*", "resource": "*", "effect": "deny"})
    rules.append({"action": "openchamber", "resource": "*", "effect": "deny"})
    rules += [{"action": f"openchamber_{tool}", "resource": "*", "effect": "allow"}
              for tool in tools.get("office_allowed", {}).get(role, [])]
    return rules


def render(head: list[str], rules: list[dict], body: str) -> str:
    lines = ["---", *head, "permissions:"]
    for rule in rules:
        lines.append(f"  - action: {json.dumps(rule['action'], ensure_ascii=False)}")
        lines.append(f"    resource: {json.dumps(rule['resource'], ensure_ascii=False)}")
        lines.append(f"    effect: {rule['effect']}")
    return "\n".join(lines) + "\n---\n" + body


def build(role: str, manifest: dict) -> str:
    head, rules, body = parse((AGENTS / f"{role}.md").read_text(encoding="utf-8"))
    kept: list[dict] = []
    for rule in rules:
        if is_generated(rule) or rule in kept:
            continue
        kept.append(rule)
    return render(head, kept + tool_rules(role, manifest) + harness_write_rules(), body)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="только проверить, что файлы совпадают с манифестом")
    args = parser.parse_args()
    manifest = json.loads((ROOT / "skills" / "tree.json").read_text(encoding="utf-8"))
    stale: list[str] = []
    for role in sorted(path.stem for path in AGENTS.glob("*.md")):
        updated = build(role, manifest)
        path = AGENTS / f"{role}.md"
        if path.read_text(encoding="utf-8") != updated:
            stale.append(role)
            if not args.check:
                path.write_text(updated, encoding="utf-8")
    if args.check:
        print(json.dumps({"ok": not stale, "stale": stale}, ensure_ascii=False))
        return 1 if stale else 0
    print(f"обновлены роли: {', '.join(stale) or 'нет изменений'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
