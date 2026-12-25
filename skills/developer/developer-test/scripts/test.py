#!/usr/bin/env python3
"""Проверки проекта: plan, fmt, lint, test, build, smoke, verify.

Операции выполняют команды проекта из профиля `.harness/project.json` или команды адаптера стека.
Команды запускаются списком аргументов без оболочки, с таймаутом и полным журналом. Результат — конверт
общего контракта (`automation/contract.py`).

Использование:
    python3 developer-test/scripts/test.py plan [fmt|lint|test|build|smoke] [--changed]
    python3 developer-test/scripts/test.py test [--changed|--full]
    python3 developer-test/scripts/test.py fmt | lint | build | smoke
    python3 developer-test/scripts/test.py verify
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "automation"))
from contract import cli  # noqa: E402
from adapters import ADAPTERS, CargoAdapter, Step, adapter_for  # noqa: E402

OPERATIONS = ("fmt", "lint", "test", "build", "smoke")
COMMANDS = ("plan", "fmt", "lint", "test", "build", "smoke", "verify")
GIT_ENV = {"GIT_TERMINAL_PROMPT": "0"}


def load_profile(root: Path) -> dict | None:
    try:
        data = json.loads((root / ".harness" / "project.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def targets(op, profile: dict) -> list[dict]:
    """Цели проверки: компоненты профиля или корень проекта."""
    components = [item for item in profile.get("components", []) or []
                  if isinstance(item, dict) and isinstance(item.get("path"), str) and isinstance(item.get("stack"), str)]
    if components:
        return [{"id": str(item.get("id", item["path"])), "path": op.root / item["path"], "development": item}
                for item in components]
    development = profile.get("development") if isinstance(profile.get("development"), dict) else {}
    return [{"id": "root", "path": op.root, "development": development}]


def git(op, *args: str, label: str):
    return op.run(["git", "--no-optional-locks", *args], label=label, capture=True, env=GIT_ENV)


def resolve_base(op, profile: dict) -> str | None:
    repositories = [item for item in profile.get("repositories", []) or [] if isinstance(item, dict)]
    product = next((item for item in repositories if item.get("role") == "product"), repositories[0] if repositories else {})
    remote = product.get("remote") or "origin"
    base = product.get("defaultBranch") or "main"
    for ref, label in ((f"refs/remotes/{remote}/{base}", "git-base-remote"), (f"refs/heads/{base}", "git-base-local")):
        result = git(op, "rev-parse", "--verify", "--quiet", ref, label=label)
        if result.ok and (result.stdout or "").strip():
            return ref[len("refs/remotes/"):] if ref.startswith("refs/remotes/") else base
    return None


def changed_files(op, base_ref: str) -> list[str] | None:
    """Изменённые файлы: коммиты ветки относительно базы и рабочее дерево. None — определить не удалось."""
    status = git(op, "status", "--porcelain", "-z", "--untracked-files=all", label="git-status")
    diff = git(op, "diff", "--name-only", f"{base_ref}...HEAD", label="git-diff-names")
    if not status.ok or not diff.ok:
        return None
    paths = {line for line in (diff.stdout or "").splitlines() if line.strip()}
    tokens = (status.stdout or "").split("\0")
    index = 0
    while index < len(tokens):
        token = tokens[index]
        index += 1
        if len(token) < 4:
            continue
        paths.add(token[3:])
        if token[0] in "RC":
            index += 1  # исходный путь переименования
    return sorted(path for path in paths if not path.startswith(".harness/state/"))


def cargo_metadata(op, cwd: Path) -> dict | None:
    if shutil.which("cargo") is None:
        return None
    result = op.run(["cargo", "metadata", "--no-deps", "--format-version", "1"], label="cargo-metadata", cwd=cwd,
                    capture=True, env=GIT_ENV)
    if not result.ok:
        return None
    try:
        data = json.loads(result.stdout or "")
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def inside(directory: Path, path: Path) -> bool:
    return path == directory or directory in path.parents


def build_steps(op, ctx: dict, name: str, changed: list[str] | None) -> tuple[list[Step] | None, str]:
    """Шаги операции по всем целям. None — операция не задана; при блокере возвращается пустой список."""
    steps: list[Step] = []
    notes: list[str] = []
    unsupported = False
    for target in ctx["targets"]:
        development = target["development"]
        stack = development.get("stack")
        adapter = adapter_for(stack, target["path"], development)
        unsafe = adapter.unsafe()
        if unsafe:
            op.blocker("unsafe-command", f"команда профиля содержит конструкции оболочки: {unsafe}",
                       "описать команду без `;`, `|`, `&&`, перенаправлений и подстановок")
            return [], ""
        local = None
        if changed is not None:
            local = [path for path in changed if inside(target["path"], op.root / path)]
            if not local:
                notes.append(f"{target['id']}: без изменений")
                continue
        if isinstance(adapter, CargoAdapter) and local is not None and name == "test":
            adapter.metadata = cargo_metadata(op, target["path"])
        target_steps, note = adapter.steps(name, local)
        if target_steps is None:
            if stack not in ADAPTERS:
                unsupported = True
            notes.append(f"{target['id']}: {note}")
            continue
        steps += target_steps
        notes.append(f"{target['id']}: {note}")
    if not steps and unsupported:
        op.blocker("unsupported-stack", f"стек не поддержан адаптерами, а команда `{name}` не задана профилем проекта",
                   f"добавить `development.commands.{name}` в профиль или адаптер стека")
        return [], ""
    return (steps, "; ".join(notes)) if steps else (None, "; ".join(notes) or "нет целей")


def ensure_tools(op, steps: list[Step]) -> bool:
    missing = sorted({step.argv[0] for step in steps if shutil.which(step.argv[0]) is None})
    if missing:
        op.blocker("tool-missing", f"инструменты не найдены: {', '.join(missing)}",
                   "установить инструменты или изменить команды профиля")
        return False
    return True


def run_steps(op, steps: list[Step]) -> tuple[bool, str]:
    ok = True
    details: list[str] = []
    for step in steps:
        result = op.run(step.argv, label=step.label, cwd=step.cwd, capture=False, env=GIT_ENV)
        if result.timed_out:
            details.append(f"{step.label}: превышен таймаут")
            ok = False
            break
        if result.error:
            op.blocker("tool-missing", result.error, "установить инструмент или изменить команду")
            return False, "; ".join(details)
        passed = result.ok
        ok = ok and passed
        details.append(f"{step.label}: {'ok' if passed else 'код ' + str(result.exit_code)}")
    return ok, "; ".join(details)


def op_plan(op, args, ctx: dict) -> None:
    for name in ([args.operation] if args.operation else list(OPERATIONS)):
        steps, note = build_steps(op, ctx, name, ctx["changed"] if name == "test" else None)
        if op.blockers:
            return
        if steps is None:
            op.note(name, "skipped", note)
            continue
        op.note(name, "info", note)
        for step in steps:
            op.change(" ".join(step.argv), f"{name}: {step.label}")


def handle(op, args) -> None:
    """Проверки проекта: план команд, форматирование, линтер, тесты, сборка, smoke и полная проверка."""
    profile = load_profile(op.root)
    if profile is None:
        op.blocker("profile-missing", "профиль проекта `.harness/project.json` отсутствует или не прочитан",
                   "создать профиль: `office-project/scripts/project.py init --profile <файл>`")
        return
    changed = None
    if getattr(args, "changed", False):
        base_ref = resolve_base(op, profile)
        changed = changed_files(op, base_ref) if base_ref else None
        if changed is None:
            op.note("changed", "info", "не удалось определить изменённые файлы: полный набор")
        elif ".harness/project.json" in changed:
            op.note("changed", "info", "профиль проекта изменён: полный набор")
            changed = None
    ctx = {"profile": profile, "targets": targets(op, profile), "changed": changed}
    if args.command == "plan":
        op_plan(op, args, ctx)
        return
    for name in (OPERATIONS if args.command == "verify" else (args.command,)):
        steps, note = build_steps(op, ctx, name, changed if name == "test" else None)
        if op.blockers:
            return
        if steps is None:
            op.note(name, "skipped", note)
            continue
        if not ensure_tools(op, steps):
            return
        op.note(f"{name}:scope", "info", note)
        passed, detail = run_steps(op, steps)
        if op.blockers:
            return
        op.check(name, passed, detail)


def arguments(parser) -> None:
    parser.add_argument("operation", nargs="?", choices=OPERATIONS, default=None, help="операция для plan")
    parser.add_argument("--changed", action="store_true", help="проверять только область влияния изменённых файлов")
    parser.add_argument("--full", action="store_true", help="полный набор проверок (по умолчанию)")


if __name__ == "__main__":
    raise SystemExit(cli("test", handle, subcommands=COMMANDS, arguments=arguments, timeout=1800.0))
