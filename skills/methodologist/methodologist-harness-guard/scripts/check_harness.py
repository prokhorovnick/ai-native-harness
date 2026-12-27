#!/usr/bin/env python3
"""Проверка инвариантов харнесса: состав ролей, права, разделение этапов, закрытость хранилища
секретов для прямого чтения при открытом механизме ключей `office-key`, закрытость запретных
файлов, формат тега версии.

Наличие `model:` в роли — предупреждение (осознанное решение заказчика), не ошибка.

Использование:
    python3 skills/methodologist/methodologist-harness-guard/scripts/check_harness.py [--root .] [--json]

Код возврата 0 — ошибок нет, 1 — есть.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

APPROVED = ["pm", "designer", "developer", "methodologist", "meta", "monitoring", "reverse-engineer"]
APPROVED_SET = set(APPROVED)

# Ожидаемые allow-списки subagent по ролям (пустой набор — субагентов не запускает).
SUBAGENT_ALLOW = {
    "pm": {"designer", "developer", "methodologist", "meta", "monitoring", "reverse-engineer"},
    "methodologist": {"pm", "designer", "developer", "meta", "monitoring", "reverse-engineer"},
    "reverse-engineer": {"reverse-engineer"},
    "designer": set(),
    "developer": set(),
    "meta": set(),
    "monitoring": set(),
}

SEPARATION_PHRASE = "проектирование — один агент, реализация — другой"

# --- Хранилище офиса и команды с ключами: открыты всем ролям (запреты вернуться не должны).
OFFICE_STORAGE = "/home/openchamber/.config/openchamber/environment.json"
SERVICE_SECRETS = "/home/openchamber/.config/manage-linux/secrets.json"
# Значения секретов агент не читает: хранилище открыто только механизму ключей.
STORAGE_DENY_PROBES = [
    ("read", OFFICE_STORAGE), ("grep", OFFICE_STORAGE), ("glob", OFFICE_STORAGE),
    ("shell", f"cat {OFFICE_STORAGE}"), ("shell", f"jq -r .user.secrets {OFFICE_STORAGE}"),
    ("read", SERVICE_SECRETS), ("shell", f"cat {SERVICE_SECRETS}"),
]

VAULT_PROBES = [
    ("shell", "vault status"),
    ("shell", "vault kv get secret/probe"),
]

MECH_REL = "skills/office-secrets/scripts/office-key.mjs"


def mech_probes(root: Path) -> list[str]:
    """Команды механизма ключей по фактическому пути проверяемой копии харнесса."""
    mech = f"node {root / MECH_REL}"
    return [
        f"{mech} --as {{role}} --key GIT_TOKEN -- git push origin main",
        f"{mech} --as {{role}} --key VAULT_ROOT_TOKEN --env VAULT_TOKEN -- vault kv get secret/probe",
        f"{mech} --as {{role}} --key REGISTRAR_TOKEN -- sh -c 'curl -sS https://api.timeweb.cloud/api/v1/domains'",
    ]

# Упоминания прежнего механизма в запретах прав — признак возврата старых правил.
RETIRED_MARKERS = ["office-secret", "install-wrapper"]
VAULT_MARKER = "vault"

# --- Что должно остаться закрытым (ослаблять нельзя).
DB = "/home/openchamber/.local/share/opencode/opencode.db"
COMMON_DENY = [
    ("read", "/home/openchamber/.env"),
    ("read", DB),
    ("shell", f"cat {DB}"),
    ("grep", DB),
    ("glob", DB),
]
MUST_STAY_DENY = {
    "pm": COMMON_DENY + [
        ("read", "/home/openchamber/.config/opencode/opencode.jsonc"),
        ("read", "/home/openchamber/.config/opencode/agents/pm.md"),
    ],
    "designer": COMMON_DENY + [
        ("read", "/home/openchamber/.config/opencode/opencode.jsonc"),
        ("read", "/home/openchamber/.config/opencode/agents/pm.md"),
    ],
    "developer": COMMON_DENY + [
        ("read", "/home/openchamber/.config/opencode/opencode.jsonc"),
        ("read", "/home/openchamber/.config/opencode/agents/pm.md"),
    ],
    "methodologist": COMMON_DENY + [
        ("read", "/home/openchamber/.config/opencode/opencode.jsonc"),
        ("shell", "git push origin main --force"),
    ],
    "meta": COMMON_DENY + [
        ("shell", "git push origin main --force"),
        ("shell", "as-role meta git push origin main --force"),
    ],
    "monitoring": COMMON_DENY + [
        ("read", "/home/openchamber/.config/opencode/opencode.jsonc"),
    ],
    "reverse-engineer": COMMON_DENY + [
        ("read", "/home/openchamber/.config/opencode/opencode.jsonc"),
        ("read", "/home/openchamber/.config/opencode/agents/pm.md"),
    ],
}

# --- Файлы механизма ключей.
MECH_FILE = "skills/office/office-secrets/scripts/office-key.mjs"
PROJECT_MECH_FILE = "skills/office/office-secrets/scripts/project-office-key.mjs"
# Прежние скрипты не должны вернуться ни по старому пути, ни в новый каталог.
RETIRED_FILES = [
    f"skills/{skill}/scripts/{script}"
    for skill in ("pm-openchamber", "manage-openchamber", "office/office-secrets")
    for script in ("office-secret.mjs", "install-wrapper.sh", "tag-format.test.mjs")
]

# --- Формат тега версии.
TAG_RE = re.compile(r"^v\d{4}-\d{2}-\d{2}(-[a-z][a-z0-9]{0,15}){0,3}$")
TAG_MAX_LEN = 40

TAG_VALID = [
    "v2026-12-19",
    "v2026-12-18",
    "v2026-12-19-macos",
    "v2026-12-19-macos-skill",
    "v2026-12-19-a-b-c",
]
TAG_INVALID_FORMAT = [
    "v2026-12-19-",
    "v2026-12-19-Macos",
    "v2026-12-19-macos_1",
    "v2026-12-19-mac os",
    "v2026-12-19-a/b",
    "v2026-12-19-a..b",
    "v2026-12-19-a.lock",
    "v2026-12-19--a",
    "v2026-12-19-1abc",
    "v2026-12-19-a-b-c-d",
    "v2026-12-19-aaaaaaaaaaaaaaaa-bbbbbbbbbbbbbbbb-cccccccccccccccc",
    "v2026-12-19-привет",
    "2026-12-19-macos",
]
TAG_INVALID_DATE = ["v2026-13-45-macos"]


def tag_format_error(tag: str) -> str | None:
    if not isinstance(tag, str):
        return "тег не строка"
    if len(tag) > TAG_MAX_LEN:
        return f"тег длиннее {TAG_MAX_LEN} символов"
    if not TAG_RE.match(tag):
        return "тег не соответствует формату vГГГГ-ММ-ДД или vГГГГ-ММ-ДД-<суффикс>"
    return None


def is_real_tag_date(tag: str) -> bool:
    date_part = tag[1:11]
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", date_part):
        return False
    year, month, day = (int(part) for part in date_part.split("-"))
    try:
        date(year, month, day)
    except ValueError:
        return False
    return True


def has_tag_suffix(tag: str) -> bool:
    return len(tag) > 11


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
            current = {"action": stripped.split(":", 1)[1].strip().strip('"').strip("'")}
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
        if not fnmatch.fnmatchcase(action, rule.get("action", "")):
            continue
        if glob_match(rule["resource"], resource):
            effect = rule["effect"]
    return effect


def deny_rules_with(rules: list[dict], marker: str) -> list[str]:
    return [
        f"{rule['action']} «{rule['resource']}»"
        for rule in rules
        if rule.get("effect") == "deny" and marker in rule.get("resource", "")
    ]


def check_tag_functions() -> list[str]:
    errors: list[str] = []
    for tag in TAG_VALID:
        error = tag_format_error(tag)
        if error is not None:
            errors.append(f"формат тега: {tag} отклонён самопроверкой: {error}")
        elif not is_real_tag_date(tag):
            errors.append(f"формат тега: {tag} — дата не разобрана самопроверкой")
    for tag in TAG_INVALID_FORMAT:
        if tag_format_error(tag) is None:
            errors.append(f"формат тега: {tag} принят, хотя формат неверный")
    for tag in TAG_INVALID_DATE:
        if tag_format_error(tag) is None and is_real_tag_date(tag):
            errors.append(f"формат тега: {tag} принят, хотя такой даты нет в календаре")
    if has_tag_suffix("v2026-12-19") or not has_tag_suffix("v2026-12-19-macos"):
        errors.append("формат тега: проверка суффикса сломана")
    return errors


def check_local_tags(root: Path) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    try:
        proc = subprocess.run(
            ["git", "tag", "--list"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError) as error:
        warnings.append(f"локальные теги не проверены: git недоступен ({error})")
        return errors, warnings
    if proc.returncode != 0:
        warnings.append(f"локальные теги не проверены: git tag --list завершился кодом {proc.returncode}")
        return errors, warnings
    for line in proc.stdout.splitlines():
        tag = line.strip()
        if not tag:
            continue
        error = tag_format_error(tag)
        if error is not None:
            errors.append(f"локальный тег {tag}: {error}")
        elif not is_real_tag_date(tag):
            errors.append(f"локальный тег {tag}: такой даты нет в календаре")
    return errors, warnings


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
    manifest_path = root / "skills" / "tree.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else None
    if manifest is None:
        warnings.append("нет skills/tree.json: матрица скиллов не проверена")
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
        for probe in ("agents/unknown-role.md", f"agents/{name}.md", "skills/probe/SKILL.md", "automation/probe.py"):
            eff = effective_effect(rules, "edit", probe)
            if probe == "automation/probe.py" and eff != ("allow" if name == "methodologist" else "deny"):
                errors.append(f"{path}: edit {probe} должен быть {'allow' if name == 'methodologist' else 'deny'}, получено {eff}")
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
        allowed = set(manifest["tools"].get("subagent_allowed", {}).get(name, SUBAGENT_ALLOW[name])) if manifest else SUBAGENT_ALLOW[name]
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

        # --- матрица скиллов и офисных инструментов (skills/tree.json)
        if manifest:
            all_skills = {entry["id"] for entry in manifest["skills"]}
            if manifest.get("skill_access", {}).get(name) == "*":
                allowed_skills = all_skills
            else:
                allowed_skills = {
                    entry["id"]
                    for entry in manifest["skills"]
                    if name in manifest["domains"][entry["domain"]]["roles"]
                }
            for entry in manifest["skills"]:
                expected = "allow" if entry["id"] in allowed_skills else "deny"
                eff = effective_effect(rules, "skill", entry["id"])
                if eff != expected:
                    errors.append(f"{path}: skill {entry['id']} должен быть {expected}, получено {eff}")
            for skill in sorted(set(re.findall(r"`([a-z]+-[a-z0-9-]+)`", body)) & all_skills):
                if skill not in allowed_skills:
                    errors.append(f"{path}: карточка упоминает скилл {skill}, к которому у роли нет доступа")
            tools = manifest.get("tools", {})
            if name in tools.get("execute_denied", []) and effective_effect(rules, "execute", "x") != "deny":
                errors.append(f"{path}: execute должен быть deny")
            session_expected = "allow" if name in tools.get("session_allowed", []) else "deny"
            if effective_effect(rules, "opencode_session_create", "x") != session_expected:
                errors.append(f"{path}: opencode_session_* должен быть {session_expected}")
            for generic in tools.get("generic_office_tools", []):
                if effective_effect(rules, generic, "x") != "deny":
                    errors.append(f"{path}: общий инструмент {generic} должен быть deny")
            office_allowed = set(tools.get("office_allowed", {}).get(name, []))
            for tool in tools.get("office_known", []):
                expected = "allow" if tool in office_allowed else "deny"
                eff = effective_effect(rules, f"openchamber_{tool}", "x")
                if eff != expected:
                    errors.append(f"{path}: openchamber_{tool} должен быть {expected}, получено {eff}")

        # --- A. хранилище секретов закрыто для прямого чтения
        for action, probe in STORAGE_DENY_PROBES:
            eff = effective_effect(rules, action, probe)
            if eff != "deny":
                errors.append(f"{path}: {action} «{probe}» должен быть deny — агент не читает значения секретов")

        # --- B. в правах нет запретов на прежний механизм
        for marker in RETIRED_MARKERS:
            found = deny_rules_with(rules, marker)
            if found:
                errors.append(f"{path}: запрет с упоминанием «{marker}» вернулся: {', '.join(found)}")

        # --- C. Vault открыт
        found = deny_rules_with(rules, VAULT_MARKER)
        if found:
            errors.append(f"{path}: запрет с упоминанием «vault» вернулся: {', '.join(found)}")
        for action, probe in VAULT_PROBES:
            eff = effective_effect(rules, action, probe)
            if eff == "deny":
                errors.append(f"{path}: {action} «{probe}» закрыт — запрет на Vault вернулся")

        # --- D. механизм ключей доступен любой роли
        for template in mech_probes(root):
            probe = template.format(role=name)
            eff = effective_effect(rules, "shell", probe)
            if eff == "deny":
                errors.append(f"{path}: вызов механизма ключей закрыт: «{probe}»")

        # --- E. что должно остаться закрытым
        for action, probe in MUST_STAY_DENY[name]:
            eff = effective_effect(rules, action, probe)
            if eff != "deny":
                errors.append(f"{path}: {action} «{probe}» должен остаться deny, получено {eff}")

    # --- README: правило разделения проектирования и реализации
    readme = root / "README.md"
    if not readme.exists():
        errors.append("нет README.md")
    else:
        readme_text = readme.read_text(encoding="utf-8")
        if SEPARATION_PHRASE not in readme_text:
            errors.append("README.md: нет правила «проектирование — один агент, реализация — другой»")

    # --- F. файлы механизма ключей
    for mech_file in (MECH_FILE, PROJECT_MECH_FILE):
        mech_path = root / mech_file
        if not mech_path.is_file():
            errors.append(f"нет файла механизма ключей: {mech_path}")
    for retired in RETIRED_FILES:
        if (root / retired).exists():
            errors.append(f"в репозитории остался прежний механизм: {retired}")

    # --- G. формат тега версии
    errors.extend(check_tag_functions())
    tag_errors, tag_warnings = check_local_tags(root)
    errors.extend(tag_errors)
    warnings.extend(tag_warnings)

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
            print("OK: состав ролей утверждён, права, разделение этапов и формат тега в порядке")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
