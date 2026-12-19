#!/usr/bin/env python3
"""Проверка инвариантов харнесса: состав ролей, права, разделение этапов,
закрытость хранилища офиса и обёртки `office-secret`.

Наличие `model:` в роли — предупреждение (осознанное решение заказчика), не ошибка.

Использование:
    python3 skills/methodologist-harness-guard/scripts/check_harness.py [--root .] [--json]

Код возврата 0 — ошибок нет, 1 — есть.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

APPROVED = ["pm", "designer", "developer", "methodologist", "meta", "monitoring"]
APPROVED_SET = set(APPROVED)

# Ожидаемые allow-списки subagent по ролям (пустой набор — субагентов не запускает).
SUBAGENT_ALLOW = {
    "pm": {"designer", "developer", "methodologist", "meta", "monitoring"},
    "methodologist": {"pm", "designer", "developer", "meta", "monitoring"},
    "designer": set(),
    "developer": set(),
    "meta": set(),
    "monitoring": set(),
}

SEPARATION_PHRASE = "проектирование — один агент, реализация — другой"

# Хранилище офиса и обёртка `office-secret`: шаблоны прав и пробы для проверки.
WRAPPER_BIN = "/home/openchamber/.local/share/office-secrets/office-secret"
WRAPPER_ALLOW = f"{WRAPPER_BIN} *"
STORAGE_READ_PROBE = "/home/openchamber/.config/openchamber/environment.json"
STORAGE_SHELL_PROBE = f"cat {STORAGE_READ_PROBE}"
WRAPPER_READ_PROBE = "/home/openchamber/.local/share/office-secrets/audit.jsonl"
WRAPPER_EDIT_PROBE = WRAPPER_BIN
WRAPPER_SHELL_PROBE = f"cat {WRAPPER_READ_PROBE}"
WRAPPER_CALL_PROBE = f"{WRAPPER_BIN} git-push --as methodologist --repo ai-native-harness --branch main"

# Команда установки обёртки силами `meta` (запасной вариант дизайна, раздел 13.7):
# одна простая команда без имени обёртки — движок прав разбирает составные команды на простые.
META_INSTALL_SRC = "skills/pm-openchamber/scripts/install-wrapper.sh"
META_INSTALL_CMD = "/bin/sh /data/projects/ai-native-harness/skills/pm-openchamber/scripts/install-wrapper.sh"


def parse_frontmatter(text: str) -> tuple[str, str]:
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    if not m:
        return "", text
    return m.group(1), m.group(2)


def parse_permissions(fm: str) -> list[dict]:
    rules: list[dict] = []
    current: dict | None = None
    for line in fm.splitlines():
        stripped = line.strip()
        if stripped.startswith("- action:"):
            if current:
                rules.append(current)
            current = {"action": stripped.split(":", 1)[1].strip()}
        elif current is not None and ":" in stripped:
            key, _, value = stripped.partition(":")
            value = value.strip().strip('"').strip("'")
            if key.strip() in ("resource", "effect"):
                current[key.strip()] = value
    if current:
        rules.append(current)
    return [r for r in rules if "action" in r and "resource" in r and "effect" in r]


def glob_match(pattern: str, path: str) -> bool:
    # В правах OpenCode `*` совпадает с любыми символами, включая `/` и перевод строки.
    regex = "^" + re.escape(pattern).replace(r"\*", ".*") + "$"
    return re.match(regex, path, re.DOTALL) is not None


def effective_effect(rules: list[dict], action: str, resource: str) -> str | None:
    effect = None
    for rule in rules:
        if rule.get("action") != action:
            continue
        if glob_match(rule["resource"], resource):
            effect = rule["effect"]
    return effect


def check(root: Path) -> tuple[list[str], list[str], dict]:
    errors: list[str] = []
    warnings: list[str] = []
    agents_dir = root / "agents"
    if not agents_dir.is_dir():
        return [f"нет каталога agents: {agents_dir}"], warnings, {}

    files = sorted(p.stem for p in agents_dir.glob("*.md"))
    if set(files) != APPROVED_SET:
        extra = sorted(set(files) - APPROVED_SET)
        missing = sorted(APPROVED_SET - set(files))
        if extra:
            errors.append("неутверждённые роли в agents/: " + ", ".join(extra))
        if missing:
            errors.append("нет утверждённых ролей: " + ", ".join(missing))

    roles_info: dict[str, dict] = {}
    # Команда установки обёртки должна быть одной простой командой: составную движок прав не сопоставит целиком.
    for token in ("&&", "||", ";", "|", "\n", "*"):
        if token in META_INSTALL_CMD:
            errors.append(f"команда установки обёртки не должна содержать «{token}»: {META_INSTALL_CMD}")
    for name in sorted(set(files) & APPROVED_SET):
        path = agents_dir / f"{name}.md"
        text = path.read_text(encoding="utf-8")
        fm, body = parse_frontmatter(text)
        if not fm:
            errors.append(f"{path}: нет frontmatter")
            continue
        for key in ("description:", "mode:", "permissions:"):
            if key not in fm:
                errors.append(f"{path}: нет поля {key[:-1]}")
        if re.search(r"^model\s*:", fm, re.M):
            warnings.append(f"{path}: закреплён model: (осознанное решение заказчика)")
        rules = parse_permissions(fm)
        roles_info[name] = {"permissions": len(rules)}

        # --- edit на agents/skills
        for probe in ("agents/unknown-role.md", f"agents/{name}.md", "skills/probe/SKILL.md"):
            eff = effective_effect(rules, "edit", probe)
            if name == "methodologist":
                if probe == "agents/unknown-role.md" and eff != "deny":
                    errors.append(f"{path}: edit {probe} должен быть deny, получено {eff}")
                if probe == f"agents/{name}.md" and eff != "allow":
                    errors.append(f"{path}: edit {probe} должен быть allow, получено {eff}")
                if probe == "skills/probe/SKILL.md" and eff != "allow":
                    errors.append(f"{path}: edit нового скилла должен быть allow, получено {eff}")
            else:
                if eff != "deny":
                    errors.append(f"{path}: edit {probe} должен быть deny, получено {eff}")
                if probe.endswith(".md") and probe.startswith("agents/") and eff == "allow":
                    errors.append(f"{path}: агент не должен править роли")

        # methodologist: все allow-правила на agents должны быть точечными файлами утверждённых ролей
        if name == "methodologist":
            for rule in rules:
                if rule["action"] == "edit" and rule["effect"] == "allow" and "agents" in rule["resource"]:
                    res = rule["resource"]
                    if res.endswith("/*") or res.endswith("/**"):
                        errors.append(f"{path}: широкий edit allow на агентов: {res}")
                    elif "/agents/" in res or res.startswith("agents/"):
                        tail = res.rsplit("/", 1)[-1]
                        if tail not in {f"{r}.md" for r in APPROVED}:
                            errors.append(f"{path}: edit allow на неутверждённый файл роли: {res}")

        # --- subagent allowlist
        allowed = SUBAGENT_ALLOW[name]
        for probe in ["unknown-role", "architect"]:
            eff = effective_effect(rules, "subagent", probe)
            if eff != "deny":
                errors.append(f"{path}: subagent {probe} должен быть deny, получено {eff}")
        for role in sorted(APPROVED_SET):
            eff = effective_effect(rules, "subagent", role)
            if role in allowed and eff != "allow":
                errors.append(f"{path}: subagent {role} должен быть allow, получено {eff}")
            if role not in allowed and eff == "allow":
                errors.append(f"{path}: subagent {role} не должен быть allow")

        # --- хранилище офиса закрыто у всех ролей: чтение и команды
        for action, probe in (("read", STORAGE_READ_PROBE), ("shell", STORAGE_SHELL_PROBE)):
            eff = effective_effect(rules, action, probe)
            if eff != "deny":
                errors.append(f"{path}: {action} «{probe}» должен быть deny, получено {eff}")

        # --- каталог обёртки и любые команды с office-secret закрыты всем ролям
        for action, probe in (
            ("shell", WRAPPER_SHELL_PROBE),
            ("read", WRAPPER_READ_PROBE),
            ("edit", WRAPPER_EDIT_PROBE),
        ):
            eff = effective_effect(rules, action, probe)
            if eff != "deny":
                errors.append(f"{path}: {action} «{probe}» должен быть deny, получено {eff}")

        # --- allow на обёртку и её установку: methodologist — вызов по точному пути, meta — команда установки
        wrapper_allows = [
            rule["resource"]
            for rule in rules
            if rule["action"] == "shell"
            and rule["effect"] == "allow"
            and ("office-secret" in rule["resource"] or "install-wrapper" in rule["resource"])
        ]
        expected_allows = {"methodologist": [WRAPPER_ALLOW], "meta": [META_INSTALL_CMD]}.get(name, [])
        if wrapper_allows != expected_allows:
            errors.append(f"{path}: allow с упоминанием обёртки или её установки должен быть {expected_allows}, получено {wrapper_allows}")

        call_effect = effective_effect(rules, "shell", WRAPPER_CALL_PROBE)
        if name == "methodologist":
            if call_effect != "allow":
                errors.append(f"{path}: запуск обёртки по точному пути должен быть allow, получено {call_effect}")
            bare_effect = effective_effect(rules, "shell", WRAPPER_BIN)
            if bare_effect != "deny":
                errors.append(f"{path}: вызов обёртки без аргументов должен быть deny, получено {bare_effect}")
        elif call_effect != "deny":
            errors.append(f"{path}: запуск обёртки должен быть deny, получено {call_effect}")

        install_effect = effective_effect(rules, "shell", META_INSTALL_CMD)
        if name == "meta":
            if install_effect != "allow":
                errors.append(f"{path}: команда установки обёртки должна быть allow, получено {install_effect}")
            for probe in (
                f"{META_INSTALL_CMD} && {WRAPPER_CALL_PROBE}",
                f"{META_INSTALL_CMD} && {STORAGE_SHELL_PROBE}",
                f"{META_INSTALL_CMD} && {WRAPPER_SHELL_PROBE}",
            ):
                extended = effective_effect(rules, "shell", probe)
                if extended != "deny":
                    errors.append(f"{path}: опасное добавление к команде установки должно быть deny, получено {extended}")
        elif install_effect != "deny":
            errors.append(f"{path}: команда установки обёртки должна быть deny, получено {install_effect}")

    # --- README: правило разделения проектирования и реализации
    readme = root / "README.md"
    if not readme.exists():
        errors.append("нет README.md")
    else:
        readme_text = readme.read_text(encoding="utf-8")
        if SEPARATION_PHRASE not in readme_text:
            errors.append("README.md: нет правила «проектирование — один агент, реализация — другой»")

    # --- исходник обёртки для команды установки должен лежать в репозитории
    wrapper_src = root / META_INSTALL_SRC
    if not wrapper_src.exists():
        warnings.append(f"нет исходника обёртки в репозитории: {wrapper_src}")

    return errors, warnings, roles_info


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=".", help="корень репозитория харнесса")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    root = Path(args.root).resolve()
    errors, warnings, info = check(root)
    if args.json:
        print(json.dumps({"ok": not errors, "errors": errors, "warnings": warnings, "roles": info}, ensure_ascii=False, indent=2))
    else:
        if warnings:
            print(f"WARN: предупреждений {len(warnings)}")
            for warn in warnings:
                print(" -", warn)
        if errors:
            print(f"FAIL: нарушений {len(errors)}")
            for err in errors:
                print(" -", err)
        else:
            print("OK: состав ролей утверждён, права и разделение этапов в порядке")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
