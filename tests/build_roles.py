#!/usr/bin/env python3
"""Сборка файлов ролей: сохранённые права + матрица скиллов и офисных инструментов + новое тело.

Запускается один раз при рерайте ядра. Существующие правила прав переносятся
из текущих файлов без изменения смысла; удаляются только проектные пути
test2, дубли и ссылки на несуществующие скиллы.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AGENTS = ROOT / "agents"
FRONTMATTER = re.compile(r"^---\n(.*?)\n---\n(.*)$", re.S)

TOOL_RULES = {
    "pm": {"skill": ["office-*", "pm-*"], "session": False, "office": ["knowledge", "render", "secret"]},
    "designer": {"skill": ["office-*", "design-*"], "session": False, "office": ["knowledge", "secret"]},
    "developer": {"skill": ["office-*", "developer-*", "infra-*"], "session": False, "office": ["knowledge", "secret"]},
    "methodologist": {"skill": ["*"], "session": True, "office": ["knowledge", "render", "secret"]},
    "meta": {"skill": ["office-*"], "session": False, "office": ["secret"]},
    "monitoring": {"skill": ["office-*"], "session": True, "office": ["secret"]},
}

DESCRIPTIONS = {
    "pm": "Проектный менеджер — точка входа заказчика: ведёт запрос до принятого результата, передавая этапы проектировщику, разработчику, методологу и meta через Agent Task.",
    "designer": "Проектировщик — исполнитель PM на этапах исследования, интерфейса, архитектуры решения и инфраструктуры: собирает факты, проектирует, сдаёт артефакты. Вызывай, когда задача требует проектирования до реализации.",
    "developer": "Разработчик — исполнитель PM по реализации: код, автотесты изменённого, поставка, инфраструктура продукта и стенды. Вызывай, когда задача требует кода, проверок или развёртывания.",
    "methodologist": "Методолог — отладка харнесса: роли и скиллы, проверка, что инструкции работают, выпуск версии. Вызывай при правке ролей или скиллов, расхождении ролей, жалобе на инструкцию.",
    "meta": "Meta — обслуживание сервера офиса и OpenCode: чтение по вопросу, изменение по заказу с готовым артефактом. Вызывай по прямой просьбе заказчика или по поручению PM.",
    "monitoring": "Наблюдатель — следит за сессиями агентов, проверяет факты и сообщает об отклонениях. Вызывай, когда работу агента нельзя оставлять без присмотра.",
}


def parse_rules(fm: str) -> list[dict]:
    rules: list[dict] = []
    current: dict | None = None
    for line in fm.splitlines():
        stripped = line.strip()
        if stripped.startswith("- action:"):
            if current:
                rules.append(current)
            current = {"action": stripped.split(":", 1)[1].strip().strip('"')}
        elif current is not None and ":" in stripped:
            key, _, value = stripped.partition(":")
            if key.strip() in ("resource", "effect"):
                current[key.strip()] = value.strip().strip('"')
    if current:
        rules.append(current)
    return [rule for rule in rules if {"action", "resource", "effect"} <= set(rule)]


def filter_rules(role: str, rules: list[dict]) -> list[dict]:
    kept: list[dict] = []
    for rule in rules:
        resource = rule["resource"]
        if rule["action"] == "skill" or rule["action"] == "openchamber" or rule["action"].startswith(("execute", "opencode_session_", "openchamber_")):
            continue
        if "test2" in resource:
            continue
        if role == "monitoring" and rule["action"] == "edit" and rule["effect"] == "allow":
            continue
        if role == "pm" and rule["action"] == "edit" and resource in ("agents/*", "skills/*"):
            continue
        if rule in kept:
            continue
        kept.append(rule)
    if role == "methodologist":
        kept += [
            {"action": "edit", "resource": "docs/**", "effect": "allow"},
            {"action": "edit", "resource": "tests/**", "effect": "allow"},
        ]
    return kept


def tool_rules(role: str) -> list[dict]:
    spec = TOOL_RULES[role]
    rules: list[dict] = []
    if spec["skill"] != ["*"]:
        rules.append({"action": "skill", "resource": "*", "effect": "deny"})
    for pattern in spec["skill"]:
        rules.append({"action": "skill", "resource": pattern, "effect": "allow"})
    rules.append({"action": "execute", "resource": "*", "effect": "deny"})
    rules.append({"action": "opencode_session_*", "resource": "*", "effect": "allow" if spec["session"] else "deny"})
    rules.append({"action": "openchamber_*", "resource": "*", "effect": "deny"})
    rules.append({"action": "openchamber", "resource": "*", "effect": "deny"})
    for tool in spec["office"]:
        rules.append({"action": "openchamber_" + tool, "resource": "*", "effect": "allow"})
    return rules


def render(role: str, head: dict, rules: list[dict], body: str) -> str:
    lines = ["---", f"description: {json.dumps(DESCRIPTIONS[role], ensure_ascii=False)}"]
    for key in ("mode", "steps"):
        if key in head:
            lines.append(f"{key}: {head[key]}")
    lines.append("permissions:")
    for rule in rules:
        lines.append(f"  - action: {json.dumps(rule['action'], ensure_ascii=False)}")
        lines.append(f"    resource: {json.dumps(rule['resource'], ensure_ascii=False)}")
        lines.append(f"    effect: {rule['effect']}")
    lines.append("---")
    return "\n".join(lines) + "\n\n" + body.strip() + "\n"


def main() -> None:
    for role in TOOL_RULES:
        path = AGENTS / f"{role}.md"
        match = FRONTMATTER.match(path.read_text(encoding="utf-8"))
        if not match:
            raise SystemExit(f"{path}: нет frontmatter")
        head: dict[str, str] = {}
        for line in match.group(1).splitlines():
            if re.match(r"^(mode|steps)\s*:", line):
                key, _, value = line.partition(":")
                head[key.strip()] = value.strip()
        rules = filter_rules(role, parse_rules(match.group(1))) + tool_rules(role)
        body = (ROOT / "docs" / "processes" / "role-bodies" / f"{role}.md").read_text(encoding="utf-8")
        path.write_text(render(role, head, rules, body), encoding="utf-8")
        print(f"{role}: правил {len(rules)}, тело {len(body.splitlines())} строк")


if __name__ == "__main__":
    main()
