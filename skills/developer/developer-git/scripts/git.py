#!/usr/bin/env python3
"""Операции Git для проекта: status, sync, start, check.

Все операции возвращают конверт общего контракта (`automation/contract.py`). Мутирующие операции требуют
идентификатор поручения (`--task-id` или `--task`) и без `--apply` только показывают план.

Использование:
    python3 developer-git/scripts/git.py status [--root .] [--task <поручение.json>] [--scope <путь>…]
    python3 developer-git/scripts/git.py sync [--apply]
    python3 developer-git/scripts/git.py start [--branch <имя>] [--base <ветка>] [--apply]
    python3 developer-git/scripts/git.py check
"""
from __future__ import annotations

import fnmatch
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "automation"))
from contract import cli, secret_findings  # noqa: E402

SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,100}$")
GIT_ENV = {"GIT_TERMINAL_PROMPT": "0"}
SECRET_SCRIPTS = Path("skills") / "office" / "office-secrets" / "scripts"
COMMANDS = ("status", "sync", "start", "check")
MUTATING = ("sync", "start")


def git(op, *args: str, label: str | None = None, capture: bool = True, inspect=None):
    """Git без необязательных блокировок и без запроса учётных данных."""
    return op.run(["git", "--no-optional-locks", *args], label=label or f"git-{args[0]}", capture=capture, env=GIT_ENV, inspect=inspect)


def load_profile(root: Path) -> dict:
    path = root / ".harness" / "project.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    repositories = [item for item in data.get("repositories", []) if isinstance(item, dict)]
    product = next((item for item in repositories if item.get("role") == "product"), repositories[0] if repositories else {})
    secrets = {item.get("name"): item.get("store") for item in data.get("secrets", []) if isinstance(item, dict)}
    return {"exists": path.is_file(), "remote": product.get("remote") or "origin", "base": product.get("defaultBranch") or "main",
            "provider": product.get("provider") or "other", "secret": product.get("secret"), "secrets": secrets}


def resolve_scope(args, task) -> list[str] | None:
    if args.scope:
        return list(args.scope)
    if isinstance(task, dict) and isinstance(task.get("scope"), list):
        return [item for item in task["scope"] if isinstance(item, str)]
    return None


def in_scope(path: str, scope: list[str]) -> bool:
    for raw in scope:
        pattern = raw.strip().lstrip("./").rstrip("/")
        if not pattern:
            continue
        if pattern == "*" or path == pattern or path.startswith(pattern + "/") or fnmatch.fnmatch(path, pattern):
            return True
    return False


def parse_status(text: str) -> dict:
    """Разбор `git status --porcelain=v2 --branch -z`."""
    state = {"head": None, "branch": None, "upstream": None, "ahead": 0, "behind": 0,
             "staged": [], "unstaged": [], "untracked": [], "conflicts": []}
    tokens = text.split("\0")
    index = 0
    while index < len(tokens):
        token = tokens[index]
        index += 1
        if not token:
            continue
        if token.startswith("# "):
            key, _, value = token[2:].partition(" ")
            if key == "branch.oid":
                state["head"] = value
            elif key == "branch.head":
                state["branch"] = None if value == "(detached)" else value
            elif key == "branch.upstream":
                state["upstream"] = value
            elif key == "branch.ab":
                match = re.match(r"\+(\d+) -(\d+)", value)
                if match:
                    state["ahead"], state["behind"] = int(match.group(1)), int(match.group(2))
            continue
        kind = token[0]
        if kind in "12":
            fields = token.split(" ", 8 if kind == "1" else 9)
            if kind == "2":
                index += 1  # исходный путь переименования
            if len(fields) < 9:
                continue
            path, xy = fields[-1], fields[1]
            if len(xy) == 2:
                if xy[0] != ".":
                    state["staged"].append(path)
                if xy[1] != ".":
                    state["unstaged"].append(path)
        elif kind == "u":
            state["conflicts"].append(token.split(" ", 10)[-1])
        elif kind == "?":
            state["untracked"].append(token[2:])
    for key in ("staged", "unstaged", "untracked", "conflicts"):
        state[key] = sorted(set(state[key]))
    return state


def repo_state(op) -> dict | None:
    top = git(op, "rev-parse", "--show-toplevel", label="git-toplevel")
    if not top.ok:
        op.blocker("not-a-repository", "каталог не является рабочим деревом Git", "указать `--root` на корень репозитория")
        return None
    root = Path((top.stdout or "").strip())
    if root != op.root:
        op.blocker("root-mismatch", f"корень репозитория — {root}, передан --root {op.root}", "указать `--root` на корень репозитория")
        return None
    status = git(op, "status", "--porcelain=v2", "--branch", "-z", "--untracked-files=all", label="git-status")
    if not status.ok:
        detail = (status.error or (status.tail or "").strip()[-300:] or f"код возврата {status.exit_code}")
        op.blocker("git-status-failed", f"не удалось прочитать состояние: {detail}", "проверить состояние репозитория")
        return None
    state = parse_status(status.stdout or "")
    state["root"] = root
    state["truncated"] = status.stdout_truncated
    return state


def record_changes(op, state: dict) -> None:
    for action, key in (("staged", "staged"), ("unstaged", "unstaged"), ("untracked", "untracked"), ("conflict", "conflicts")):
        for path in state[key]:
            op.change(path, action)


def resolve_base(op, remote: str, base: str) -> str | None:
    for ref, label in ((f"refs/remotes/{remote}/{base}", "git-base-remote"), (f"refs/heads/{base}", "git-base-local")):
        result = git(op, "rev-parse", "--verify", "--quiet", ref, label=label)
        if result.ok and (result.stdout or "").strip():
            return ref[len("refs/remotes/"):] if ref.startswith("refs/remotes/") else base
    return None


def ahead_behind(op, ref: str) -> tuple[int, int] | None:
    result = git(op, "rev-list", "--left-right", "--count", f"{ref}...HEAD", label="git-ahead-behind")
    parts = (result.stdout or "").split()
    if result.ok and len(parts) == 2 and all(part.isdigit() for part in parts):
        return int(parts[1]), int(parts[0])  # (впереди, позади)
    return None


def conflicts_with(op, ref: str) -> list[str] | None:
    """Конфликты слияния HEAD с ref без изменения рабочего дерева; None — определить не удалось."""
    result = git(op, "merge-tree", "--write-tree", "--name-only", ref, "HEAD", label="git-merge-tree")
    if result.exit_code == 0:
        return []
    if result.exit_code == 1:
        return sorted({line.strip() for line in (result.stdout or "").splitlines()[1:] if line.strip()})
    return None


def remote_git(op, profile: dict, args: list[str], label: str):
    """Git-команда к удалённому репозиторию: через механизм секретов, если профиль указывает ключ."""
    name = profile.get("secret")
    if not name:
        return git(op, *args, label=label)
    store = profile["secrets"].get(name)
    script = SECRET_SCRIPTS / ("office-key.mjs" if store == "office" else "project-office-key.mjs")
    if store not in ("office", "project") or not (op.root / script).is_file():
        op.blocker("secret-unavailable", f"ключ `{name}` недоступен: хранилище `{store}` или механизм секретов не найдены",
                   "указать секрет репозитория в профиле проекта или настроить механизм `office-secrets`")
        return None
    prefix = ["node", str(op.root / script)]
    prefix += ["--as", "developer", "--key", name] if store == "office" else [name]
    return op.run(prefix + ["--", "git", *args], label=label, capture=True, env=GIT_ENV)


def fetch(op, profile: dict, remote: str) -> bool:
    result = remote_git(op, profile, ["fetch", "--prune", remote], label="git-fetch")
    if result is None:
        return False
    if not result.ok:
        detail = (result.error or (result.tail or "").strip()[-300:] or f"код возврата {result.exit_code}")
        op.blocker("fetch-failed", f"не удалось получить `{remote}`: {detail}", "проверить доступ к удалённому репозиторию и ключ")
        return False
    op.check("fetch", True, f"`{remote}` получен")
    return True


def scope_check(op, state: dict, scope: list[str] | None, extra: set[str] | None = None) -> bool:
    if scope is None:
        op.note("scope", "skipped", "границы задачи не заданы")
        return True
    changed = set(state["staged"]) | set(state["unstaged"]) | set(state["untracked"]) | set(state["conflicts"]) | set(extra or ())
    outside = sorted(path for path in changed if not in_scope(path, scope))
    detail = "все изменения в границах задачи" if not outside else f"вне границ: {', '.join(outside[:20])}"
    return op.check("scope", not outside, detail)


def scan_diff(op, label: str, diff_args: list[str]) -> set[str] | None:
    """Поиск секретов в diff потоком из журнала команды."""
    result = git(op, "diff", "--no-color", "--no-ext-diff", "--unified=0", *diff_args, label=label, capture=False,
                 inspect=lambda line: secret_findings(line, strict=True))
    return set(result.findings) if result.ok else None


def op_status(op, args, ctx: dict) -> None:
    state, remote, base = ctx["state"], ctx["remote"], ctx["base"]
    record_changes(op, state)
    url = git(op, "remote", "get-url", remote, label="git-remote")
    op.check("remote", url.ok, (url.stdout or "").strip() if url.ok else f"remote `{remote}` не настроен")
    op.check("branch", state["branch"] is not None, f"ветка {state['branch']}" if state["branch"] else "отсоединённый HEAD")
    base_ref = resolve_base(op, remote, base)
    op.check("base", base_ref is not None, f"базовая ветка {base_ref}" if base_ref else f"базовая ветка `{base}` не найдена")
    if state["upstream"]:
        op.check("upstream", state["behind"] == 0, f"{state['upstream']}: впереди {state['ahead']}, позади {state['behind']}")
    else:
        op.note("upstream", "info", "upstream не настроен")
    op.check("conflicts", not state["conflicts"], ", ".join(state["conflicts"]) if state["conflicts"] else "конфликтов нет")
    op.note("worktree", "info", f"staged {len(state['staged'])}, unstaged {len(state['unstaged'])}, untracked {len(state['untracked'])}")
    if state["truncated"]:
        op.note("worktree", "info", "список неотслеживаемых файлов обрезан пределом чтения")
    scope_check(op, state, ctx["scope"])


def op_sync(op, args, ctx: dict) -> None:
    state, profile, remote, base = ctx["state"], ctx["profile"], ctx["remote"], ctx["base"]
    if not fetch(op, profile, remote):
        return
    target = state["upstream"]
    if not target:
        target = f"{remote}/{base}"
        exists = git(op, "rev-parse", "--verify", "--quiet", f"refs/remotes/{remote}/{base}", label="git-base-remote")
        if not (exists.ok and (exists.stdout or "").strip()):
            op.blocker("base-missing", f"ветка `{base}` не найдена на `{remote}`", "проверить имя базовой ветки в профиле")
            return
    counts = ahead_behind(op, target)
    if counts is None:
        op.blocker("compare-failed", f"не удалось сравнить HEAD с {target}", "проверить историю ветки")
        return
    ahead, behind = counts
    conflicts = conflicts_with(op, target)
    if conflicts is None:
        op.note("conflicts", "skipped", "не удалось проверить слияние без рабочего дерева")
    else:
        op.check("conflicts", not conflicts, "слияние без конфликтов" if not conflicts else f"конфликты: {', '.join(conflicts[:20])}")
    if behind == 0:
        op.check("up-to-date", True, f"позади 0, впереди {ahead} относительно {target}")
        return
    op.note("up-to-date", "info", f"позади {behind}, впереди {ahead} относительно {target}")
    op.change("HEAD", f"fast-forward до {target}" if ahead == 0 else f"расхождение с {target}")
    if ahead > 0:
        op.blocker("diverged", f"ветка разошлась с {target}: впереди {ahead}, позади {behind}",
                   "влить базовую ветку вручную (rebase или merge) и повторить")
        return
    if state["staged"] or state["unstaged"] or state["conflicts"]:
        op.blocker("dirty-worktree", "рабочее дерево содержит изменения", "сохранить или отменить изменения перед обновлением")
        return
    if op.dry_run:
        op.note("plan", "info", f"будет выполнено `git merge --ff-only {target}`")
        return
    op.guard()
    merge = git(op, "merge", "--ff-only", target, label="git-ff")
    if not merge.ok:
        detail = (merge.error or (merge.tail or "").strip()[-300:] or f"код возврата {merge.exit_code}")
        op.blocker("ff-failed", f"быстрое обновление не выполнено: {detail}", "разрешить расхождение вручную")
        return
    op.mutated = True
    op.check("fast-forward", True, f"HEAD переведён на {target}")


def op_start(op, args, ctx: dict) -> None:
    state, profile, remote = ctx["state"], ctx["profile"], ctx["remote"]
    base = args.base or ctx["base"]
    name = args.branch or (f"task/{op.task_id}" if op.task_id else None)
    if not name or not SAFE_NAME.fullmatch(name) or ".." in name or name.endswith(("/", ".lock")):
        op.blocker("bad-branch-name", f"недопустимое имя ветки: {name!r}",
                   "использовать имя вида `task/<id>` из латинских букв, цифр, точки, дефиса и косой черты")
        return
    if name == base:
        op.blocker("branch-is-base", f"имя ветки задачи совпадает с базовой веткой `{base}`", "задать другое имя через `--branch`")
        return
    if not fetch(op, profile, remote):
        return
    base_ref = resolve_base(op, remote, base)
    if base_ref is None:
        op.blocker("base-missing", f"базовая ветка `{base}` не найдена", "проверить имя базовой ветки в профиле")
        return
    exists = git(op, "rev-parse", "--verify", "--quiet", f"refs/heads/{name}", label="git-branch-exists")
    if exists.ok and (exists.stdout or "").strip():
        op.blocker("branch-exists", f"ветка `{name}` уже существует", "переключиться на неё: `git switch <имя>`")
        return
    if state["staged"] or state["unstaged"] or state["conflicts"]:
        op.blocker("dirty-worktree", "рабочее дерево содержит изменения", "сохранить или отменить изменения перед созданием ветки")
        return
    op.check("base", True, f"база: {base_ref}")
    op.check("worktree", True, "рабочее дерево чистое" + (f", untracked: {len(state['untracked'])}" if state["untracked"] else ""))
    op.change("HEAD", f"создать ветку {name} от {base_ref}")
    if op.dry_run:
        op.note("plan", "info", f"будет выполнено `git switch -c {name} {base_ref}`")
        return
    op.guard()
    result = git(op, "switch", "-c", name, base_ref, label="git-switch")
    if not result.ok:
        detail = (result.error or (result.tail or "").strip()[-300:] or f"код возврата {result.exit_code}")
        op.blocker("switch-failed", f"ветка не создана: {detail}", "проверить состояние репозитория")
        return
    op.mutated = True
    op.check("branch-created", True, name)


def op_check(op, args, ctx: dict) -> None:
    state, remote, base, scope = ctx["state"], ctx["remote"], ctx["base"], ctx["scope"]
    record_changes(op, state)
    base_ref = resolve_base(op, remote, base)
    if base_ref is None:
        op.blocker("base-missing", f"базовая ветка `{base}` не найдена", "проверить имя базовой ветки в профиле")
        return
    op.check("branch", state["branch"] is not None, f"ветка {state['branch']}" if state["branch"] else "отсоединённый HEAD")
    dirty = bool(state["staged"] or state["unstaged"] or state["conflicts"] or state["untracked"])
    on_base = state["branch"] == base
    op.check("base-branch", not (on_base and dirty),
             "работа ведётся в базовой ветке" if on_base and dirty else f"ветка задачи {state['branch']}")
    op.check("conflicts", not state["conflicts"], ", ".join(state["conflicts"]) if state["conflicts"] else "конфликтов нет")
    log = git(op, "log", "--format=%H%x09%an%x09%ae%x09%s", f"{base_ref}..HEAD", label="git-log")
    identity = git(op, "var", "GIT_AUTHOR_IDENT", label="git-identity")
    match = re.search(r"<([^>]+)>", identity.stdout or "")
    email = match.group(1).strip() if match else ""
    commit_paths: set[str] = set()
    if log.ok:
        commits = [line.split("\t", 3) for line in (log.stdout or "").splitlines() if line.strip()]
        foreign = [f"{item[0][:8]} {item[2]}" for item in commits if len(item) == 4 and email and item[2].lower() != email.lower()]
        op.check("foreign-commits", not foreign, "чужих коммитов нет" if not foreign else f"чужие коммиты: {', '.join(foreign[:10])}")
        names = git(op, "diff", "--name-only", f"{base_ref}...HEAD", label="git-diff-names")
        if names.ok:
            commit_paths = {line for line in (names.stdout or "").splitlines() if line.strip()}
    else:
        op.note("foreign-commits", "skipped", "не удалось прочитать историю ветки")
    if not email:
        op.note("identity", "info", "идентификатор автора не настроен: `git var GIT_AUTHOR_IDENT`")
    scope_check(op, state, scope, commit_paths)
    findings: set[str] = set()
    incomplete = False
    for label, diff_args in (("committed", [f"{base_ref}...HEAD"]), ("staged", ["--cached"]), ("unstaged", [])):
        result = scan_diff(op, f"git-diff-{label}", diff_args)
        if result is None:
            incomplete = True
        else:
            findings |= result
    if findings:
        op.blocker("secret-in-diff", f"в изменениях найдены секреты ({', '.join(sorted(findings))})",
                   "убрать значения секретов из изменений и повторить")
    elif incomplete:
        op.blocker("diff-unreadable", "не удалось прочитать diff: проверка секретов неполная", "проверить состояние репозитория")
    else:
        op.check("secrets", True, "секретов в изменениях не найдено")
    if state["upstream"]:
        op.note("upstream", "info", f"{state['upstream']}: впереди {state['ahead']}, позади {state['behind']}")
    else:
        op.note("upstream", "info", "ветка не отправлена на сервер")


HANDLERS = {"status": op_status, "sync": op_sync, "start": op_start, "check": op_check}


def handle(op, args) -> None:
    """Операции Git: состояние, синхронизация, ветка задачи, проверка перед сдачей."""
    profile = load_profile(op.root)
    remote = args.remote or profile["remote"]
    base = args.base or profile["base"]
    if not SAFE_NAME.fullmatch(remote) or not SAFE_NAME.fullmatch(base):
        op.blocker("bad-remote-or-base", f"недопустимые имена remote/base: {remote!r} / {base!r}",
                   "исправить профиль проекта или аргументы")
        return
    state = repo_state(op)
    if state is None:
        return
    HANDLERS[args.command](op, args, {"state": state, "profile": profile, "remote": remote, "base": base,
                                      "scope": resolve_scope(args, op.task)})


def arguments(parser) -> None:
    parser.add_argument("--scope", action="append", default=None, help="граница задачи: путь или шаблон (можно повторять)")
    parser.add_argument("--base", default=None, help="базовая ветка (по умолчанию из профиля проекта)")
    parser.add_argument("--remote", default=None, help="имя remote (по умолчанию из профиля проекта)")
    parser.add_argument("--branch", default=None, help="имя ветки задачи для start (по умолчанию task/<id>)")


if __name__ == "__main__":
    raise SystemExit(cli("git", handle, mutating=MUTATING, subcommands=COMMANDS, arguments=arguments, timeout=300.0))
