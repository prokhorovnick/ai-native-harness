#!/usr/bin/env python3
"""Операции Git для проекта: status, sync, start, check, commit, push, mr, submit, merge.

Все операции возвращают конверт общего контракта (`automation/contract.py`). Мутирующие операции требуют
идентификатор поручения (`--task-id` или `--task`) и без `--apply` только показывают план.

Использование:
    python3 developer-git/scripts/git.py status [--root .] [--task <поручение.json>] [--scope <путь>…]
    python3 developer-git/scripts/git.py sync [--apply]
    python3 developer-git/scripts/git.py start [--branch <имя>] [--base <ветка>] [--apply]
    python3 developer-git/scripts/git.py check
    python3 developer-git/scripts/git.py commit --task <поручение.json> --message "fix(app): …" [--file <путь>…] [--apply]
    python3 developer-git/scripts/git.py push [--apply]
    python3 developer-git/scripts/git.py mr [--title <заголовок>] [--body-file <файл>] [--apply]
    python3 developer-git/scripts/git.py submit --task <поручение.json> --message "…" [--apply]
    python3 developer-git/scripts/git.py merge --mr <номер> --confirm <номер> --verdict <вердикт PM> [--apply]
"""
from __future__ import annotations

import fnmatch
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "automation"))
from contract import cli, secret_findings  # noqa: E402
from hosting import parse_remote  # noqa: E402

SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,100}$")
GIT_ENV = {"GIT_TERMINAL_PROMPT": "0"}
SECRET_SCRIPTS = Path("skills") / "office" / "office-secrets" / "scripts"
COMMANDS = ("status", "sync", "start", "check", "commit", "push", "mr", "submit", "merge")
MUTATING = ("sync", "start", "commit", "push", "mr", "submit", "merge")
COMMIT_HEADER = re.compile(r"^(feat|fix|docs|test|refactor|perf|build|ci|chore|revert)(\([a-z0-9._/-]+\))?!?: \S.*$")


def git(op, *args: str, label: str | None = None, capture: bool = True, inspect=None):
    """Git без необязательных блокировок и без запроса учётных данных."""
    return op.run(["git", "--no-optional-locks", *args], label=label or f"git-{args[0]}", capture=capture, env=GIT_ENV, inspect=inspect)


def project_root(start: Path) -> Path:
    """Корень проекта: ближайший каталог вверх с `.harness/project.json`.

    Компонентные репозитории продукта лежат внутри проекта рядом с `.opencode/` и `.harness/`,
    поэтому профиль ищется вверх по дереву, а не только в корне репозитория.
    """
    for candidate in [start, *start.parents]:
        if (candidate / ".harness" / "project.json").is_file():
            return candidate
    return start


def load_profile(root: Path) -> dict:
    base = project_root(root)
    path = base / ".harness" / "project.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    repositories = [item for item in data.get("repositories", []) if isinstance(item, dict)]
    product = next((item for item in repositories if item.get("role") == "product"),
                   repositories[0] if repositories else {})
    secrets = {item.get("name"): item.get("store") for item in data.get("secrets", []) if isinstance(item, dict)}
    return {"exists": path.is_file(), "remote": product.get("remote") or "origin", "base": product.get("defaultBranch") or "main",
            "provider": product.get("provider") or "other", "secret": product.get("secret"), "secrets": secrets,
            "project": str(base)}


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


def secret_script(op, profile: dict) -> Path | None:
    """Файл механизма секретов: ищется в корне проекта, в установленной копии `.opencode/` и в корне репозитория."""
    base = Path(profile.get("project") or op.root)
    roots = (base, op.root)
    candidates = []
    for root in roots:
        candidates.append(root / SECRET_SCRIPTS)
        candidates.append(root / ".opencode" / SECRET_SCRIPTS)
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return None


def remote_git(op, profile: dict, args: list[str], label: str):
    """Git-команда к удалённому репозиторию: через механизм секретов, если профиль указывает ключ."""
    name = profile.get("secret")
    if not name:
        return git(op, *args, label=label)
    store = profile["secrets"].get(name)
    directory = secret_script(op, profile)
    script = (directory / ("office-key.mjs" if store == "office" else "project-office-key.mjs")) if directory else None
    if store not in ("office", "project") or script is None or not script.is_file():
        op.blocker("secret-unavailable", f"ключ `{name}` недоступен: хранилище `{store}` или механизм секретов не найдены",
                   "указать секрет репозитория в профиле проекта или настроить механизм `office-secrets`")
        return None
    prefix = ["node", str(script)]
    prefix += ["--as", "developer", "--key", name] if store == "office" else [name]
    # Проектный механизм ключей ищет запись по текущему каталогу: он должен быть корнем проекта.
    # Git при этом работает в своём репозитории — путь задаётся через -C.
    if store == "project" and profile.get("project"):
        prefix += ["--", "git", "-C", str(op.root), *args]
        return op.run(prefix, label=label, capture=True, env=GIT_ENV, cwd=Path(profile["project"]))
    prefix += ["--", "git", *args]
    return op.run(prefix, label=label, capture=True, env=GIT_ENV)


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
    if args.order and name is None:
        name = f"{args.order_type}/{args.order}"
    if not name or not SAFE_NAME.fullmatch(name) or ".." in name or name.endswith(("/", ".lock")):
        op.blocker("bad-branch-name", f"недопустимое имя ветки: {name!r}",
                   "использовать имя вида `task/<id>` или `feature/<id заказа>` из латинских букв, цифр, точки, дефиса и косой черты")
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


def author_email(op) -> str:
    identity = git(op, "var", "GIT_AUTHOR_IDENT", label="git-identity")
    match = re.search(r"<([^>]+)>", identity.stdout or "")
    return match.group(1).strip() if match else ""


def branch_commits(op, base_ref: str) -> list[list[str]] | None:
    log = git(op, "log", "--format=%H%x09%an%x09%ae%x09%s", f"{base_ref}..HEAD", label="git-log")
    if not log.ok:
        return None
    return [line.split("\t", 3) for line in (log.stdout or "").splitlines() if line.strip()]


def scan_file(path: Path) -> set[str]:
    """Поиск секретов в неотслеживаемом файле; двоичные файлы не сканируются."""
    findings: set[str] = set()
    try:
        with open(path, "rb") as stream:
            for raw in stream:
                if b"\0" in raw:
                    return set()
                findings.update(secret_findings(raw.decode("utf-8", errors="replace"), strict=True))
    except OSError:
        return set()
    return findings


def precheck(op, ctx: dict, paths: list[str] | None = None) -> bool:
    """Проверки перед коммитом: ветка задачи, конфликты, чужие коммиты, секреты."""
    state, remote, base = ctx["state"], ctx["remote"], ctx["base"]
    ok = op.check("branch", state["branch"] is not None and state["branch"] != base,
                  f"ветка {state['branch']}" if state["branch"] and state["branch"] != base
                  else "работа в базовой ветке или отсоединённый HEAD")
    ok = op.check("conflicts", not state["conflicts"],
                  ", ".join(state["conflicts"]) if state["conflicts"] else "конфликтов нет") and ok
    base_ref = resolve_base(op, remote, base)
    commits = branch_commits(op, base_ref) if base_ref else None
    if commits is None:
        op.note("foreign-commits", "skipped", "не удалось прочитать историю относительно базовой ветки")
    else:
        email = author_email(op)
        foreign = [f"{item[0][:8]} {item[2]}" for item in commits if len(item) == 4 and email and item[2].lower() != email.lower()]
        ok = op.check("foreign-commits", not foreign, "чужих коммитов нет" if not foreign else f"чужие коммиты: {', '.join(foreign[:10])}") and ok
    findings: set[str] = set()
    if paths is None or paths:
        for label, diff_args in (("staged", ["--cached"]), ("unstaged", [])):
            argv = ["diff", "--no-color", "--no-ext-diff", "--unified=0", *diff_args]
            if paths is not None:
                argv += ["--", *paths]
            result = git(op, *argv, label=f"git-diff-{label}", capture=False, inspect=lambda line: secret_findings(line, strict=True))
            if result.ok:
                findings.update(result.findings)
    untracked = state["untracked"] if paths is None else [path for path in state["untracked"] if path in paths]
    for path in untracked:
        findings.update(scan_file(op.root / path))
    if findings:
        op.blocker("secret-in-diff", f"в изменениях найдены секреты ({', '.join(sorted(findings))})",
                   "убрать значения секретов из изменений и повторить")
        return False
    op.check("secrets", True, "секретов в изменениях не найдено")
    return ok


def commit_message(op, args) -> str | None:
    if args.message_file:
        try:
            text = Path(args.message_file).read_text(encoding="utf-8")
        except OSError as error:
            op.blocker("message-unreadable", f"файл сообщения не прочитан: {error}", "передать читаемый файл")
            return None
    elif args.message is not None:
        text = args.message
    else:
        op.blocker("message-missing", "сообщение коммита не задано", "передать `--message` или `--message-file`")
        return None
    text = text.strip("\n")
    header = text.splitlines()[0] if text else ""
    if not COMMIT_HEADER.fullmatch(header) or len(header) > 72:
        op.blocker("bad-commit-message", f"заголовок не по Conventional Commits или длиннее 72 символов: {header!r}",
                   "формат `тип(область): описание`; типы: feat, fix, docs, test, refactor, perf, build, ci, chore, revert")
        return None
    return text + "\n"


def select_paths(op, state: dict, scope: list[str] | None, explicit: list[str] | None) -> list[str] | None:
    """Файлы к коммиту: явный список или все изменения в границах задачи. Выборочный индекс, без `add -A`."""
    if explicit:
        invalid = [path for path in explicit
                   if not path.strip() or path.startswith("-") or Path(path).is_absolute() or ".." in Path(path).parts]
        if invalid:
            op.blocker("bad-path", f"недопустимые пути: {', '.join(invalid)}", "передать относительные пути внутри проекта")
            return None
        outside = [path for path in explicit if scope is not None and not in_scope(path, scope)]
        if outside:
            op.blocker("out-of-scope", f"файлы вне границ задачи: {', '.join(outside)}", "расширить границы через PM или убрать файлы")
            return None
        return sorted(set(explicit))
    if scope is None:
        op.blocker("scope-missing", "границы задачи не заданы: нельзя выбрать файлы автоматически",
                   "передать `--task`, `--scope` или `--file`")
        return None
    changed = set(state["staged"]) | set(state["unstaged"]) | set(state["untracked"])
    return sorted(path for path in changed if in_scope(path, scope))


def op_commit(op, args, ctx: dict) -> bool:
    """Коммит выбранных файлов. True — коммит выполнен или изменений нет."""
    state, scope = ctx["state"], ctx["scope"]
    paths = select_paths(op, state, scope, args.file)
    if paths is None:
        return False
    changed_set = set(state["staged"]) | set(state["unstaged"]) | set(state["untracked"])
    changed = [path for path in paths if path in changed_set]
    if not changed:
        op.check("nothing-to-commit", True, "нет изменений для коммита")
        return True
    message = commit_message(op, args)
    if message is None:
        return False
    if not precheck(op, ctx, changed):
        op.blocker("precheck-failed", "проверки перед коммитом не пройдены", "исправить замечания из `checks` и повторить")
        return False
    header = message.splitlines()[0]
    for path in changed:
        op.change(path, "planned")
    if op.dry_run:
        op.note("plan", "info", f"будет создан коммит «{header}» из {len(changed)} файлов")
        return True
    op.guard()
    add = git(op, "add", "--", *changed, label="git-add")
    if not add.ok:
        op.blocker("add-failed", f"не удалось подготовить индекс: {(add.tail or '').strip()[-300:]}", "проверить состояние файлов")
        return False
    before = (git(op, "rev-parse", "HEAD", label="git-head").stdout or "").strip()
    commit = op.run(["git", "--no-optional-locks", "commit", "--only", "-F", "-", "--", *changed], label="git-commit",
                    capture=True, stdin=message, env=GIT_ENV)
    if not commit.ok:
        op.blocker("commit-failed", f"коммит не создан: {(commit.tail or '').strip()[-300:]}",
                   "проверить идентификатор автора, хуки и состояние индекса")
        return False
    head = (git(op, "rev-parse", "HEAD", label="git-head").stdout or "").strip()
    shown = git(op, "show", "--name-only", "--format=", "HEAD", label="git-show")
    committed = sorted(line for line in (shown.stdout or "").splitlines() if line.strip())
    if not head or head == before or committed != sorted(changed):
        op.blocker("commit-mismatch", f"содержимое коммита не совпало с выбранными файлами: {', '.join(committed)}",
                   "проверить индекс и повторить")
        return False
    op.mutated = True
    op.changes.clear()
    for path in committed:
        op.change(path, "committed")
    op.change("HEAD", f"commit {head[:8]}")
    op.evidence("commit", head, header)
    op.check("committed", True, f"{head[:8]}: {len(committed)} файлов")
    return True


def op_push(op, args, ctx: dict) -> bool:
    """Отправка ветки задачи без силовых флагов. True — ветка на сервере совпадает с HEAD."""
    state, profile, remote, base = ctx["state"], ctx["profile"], ctx["remote"], ctx["base"]
    branch = state["branch"]
    if branch is None or branch == base:
        op.blocker("on-base-branch", "отправка из базовой ветки или отсоединённого HEAD запрещена", "работать в ветке задачи")
        return False
    if not fetch(op, profile, remote):
        return False
    head = (git(op, "rev-parse", "HEAD", label="git-head").stdout or "").strip()
    remote_ref = f"refs/remotes/{remote}/{branch}"
    exists = git(op, "rev-parse", "--verify", "--quiet", remote_ref, label="git-remote-branch")
    remote_sha = (exists.stdout or "").strip() if exists.ok else ""
    if remote_sha:
        if remote_sha == head:
            op.check("up-to-date", True, f"ветка `{branch}` на сервере совпадает с HEAD")
            return True
        ancestor = git(op, "merge-base", "--is-ancestor", remote_sha, head, label="git-ancestor")
        if not ancestor.ok:
            op.blocker("remote-ahead", f"ветка `{branch}` на сервере содержит коммиты, которых нет локально ({remote_sha[:8]})",
                       "получить изменения и влить их вручную")
            return False
    op.change(f"refs/heads/{branch}", f"push {head[:8]}")
    if op.dry_run:
        op.note("plan", "info", f"будет отправлена ветка `{branch}` ({head[:8]})")
        return True
    op.guard()
    push = remote_git(op, profile, ["push", "--set-upstream", remote, f"HEAD:refs/heads/{branch}"], label="git-push")
    if push is None:
        return False
    if not push.ok:
        op.blocker("push-failed", f"отправка не выполнена: {(push.error or (push.tail or '').strip()[-300:])}",
                   "проверить доступ к репозиторию, ключ и состояние ветки на сервере")
        return False
    op.mutated = True
    verify = git(op, "rev-parse", "--verify", "--quiet", remote_ref, label="git-remote-branch")
    return op.check("pushed", verify.ok and (verify.stdout or "").strip() == head, f"ветка `{branch}` на сервере: {head[:8]}")


def api_base(op, ctx: dict) -> str | None:
    if ctx.get("api"):
        return ctx["api"]
    provider = ctx["profile"]["provider"]
    if provider != "gitea":
        op.blocker("provider-unsupported", f"API MR поддержан только для провайдера `gitea`, в профиле `{provider}`",
                   "создать MR через интерфейс провайдера или настроить профиль проекта")
        return None
    url = git(op, "remote", "get-url", ctx["remote"], label="git-remote")
    parsed = parse_remote((url.stdout or "").strip()) if url.ok else None
    if parsed is None:
        op.blocker("remote-unparsed", "адрес remote не распознан как репозиторий Gitea",
                   "использовать адрес вида https://<хост>/<владелец>/<репозиторий>")
        return None
    ctx["api"] = parsed["api"]
    return ctx["api"]


def api_call(op, ctx: dict, method: str, path: str, body: dict | None = None, expect: tuple[int, ...] = (200, 201)) -> object | None:
    """Запрос к API хостинга через механизм секретов: значение ключа только в окружении команды."""
    base = api_base(op, ctx)
    if base is None:
        return None
    profile = ctx["profile"]
    name = profile.get("secret")
    store = profile["secrets"].get(name) if name else None
    directory = secret_script(op, profile)
    script = (directory / ("office-key.mjs" if store == "office" else "project-office-key.mjs")) if directory else None
    if not name or store not in ("office", "project") or script is None or not script.is_file():
        op.blocker("secret-unavailable", f"ключ `{name}` недоступен: хранилище `{store}` или механизм секретов не найдены",
                   "указать секрет репозитория в профиле проекта или настроить механизм `office-secrets`")
        return None
    argv = ["node", str(script)]
    argv += ["--as", "developer", "--key", name] if store == "office" else [name]
    argv += ["--", sys.executable, "-B", str(Path(__file__).resolve().parent / "hosting.py"), "request", "--api-base", base,
             "--method", method, "--path", path, "--token-env", name, "--expect", ",".join(str(code) for code in expect)]
    if body is not None:
        argv += ["--body-file", str(op.write_private("api-body.json", json.dumps(body, ensure_ascii=False)))]
    cwd = Path(profile["project"]) if store == "project" and profile.get("project") else op.root
    result = op.run(argv, label=f"api-{method.lower()}", capture=True, env=GIT_ENV, cwd=cwd)
    if result.error or result.timed_out:
        op.blocker("api-failed", f"{method} {path}: {result.error or 'превышен таймаут'}", "проверить доступность сервера")
        return None
    try:
        payload = json.loads(result.stdout or "{}")
    except json.JSONDecodeError:
        op.blocker("api-failed", f"{method} {path}: ответ не разобран как JSON", "проверить адрес API и версию сервера")
        return None
    if payload.get("status") == 0:
        op.blocker("api-failed", f"{method} {path}: {str(payload.get('error') or '')[:300]}", "проверить доступность сервера")
        return None
    if result.exit_code != 0 or payload.get("status") not in expect:
        detail = str(payload.get("json") or payload.get("text") or payload.get("error") or "")[:300]
        op.blocker("api-rejected", f"{method} {path}: код {payload.get('status')}: {detail}",
                   "проверить права ключа и состояние репозитория")
        return None
    return payload.get("json") if payload.get("json") is not None else {}


def find_mr(op, ctx: dict, branch: str) -> tuple[bool, dict | None]:
    pulls = api_call(op, ctx, "GET", "/pulls?state=open&limit=50", expect=(200,))
    if pulls is None:
        return False, None
    if not isinstance(pulls, list):
        op.blocker("api-unexpected", "список MR получен не как массив", "проверить версию сервера Gitea")
        return False, None
    return True, next((item for item in pulls if isinstance(item, dict) and (item.get("head") or {}).get("ref") == branch), None)


def mr_texts(op, args, ctx: dict, branch: str) -> tuple[str, str] | None:
    base_ref = resolve_base(op, ctx["remote"], ctx["base"])
    if args.title:
        title = args.title
    else:
        subject = git(op, "log", "-1", "--format=%s", label="git-subject")
        title = (subject.stdout or "").strip()
    if not title:
        op.blocker("title-missing", "заголовок MR не задан и не выводится из коммитов", "передать `--title`")
        return None
    if args.body_file:
        try:
            body = Path(args.body_file).read_text(encoding="utf-8")
        except OSError as error:
            op.blocker("body-unreadable", f"файл описания не прочитан: {error}", "передать читаемый файл")
            return None
    elif args.body:
        body = args.body
    else:
        lines = [f"Поручение: {op.task_id or '—'}", ""]
        commits = branch_commits(op, base_ref) if base_ref else None
        lines += [f"- {item[0][:8]} {item[3]}" for item in commits or [] if len(item) == 4]
        body = "\n".join(lines) + "\n"
    return title, body


def op_mr(op, args, ctx: dict) -> bool:
    """MR для ветки задачи: открытый MR используется повторно, иначе создаётся новый."""
    branch, base = ctx["state"]["branch"], ctx["base"]
    if branch is None or branch == base:
        op.blocker("on-base-branch", "MR из базовой ветки или отсоединённого HEAD не создаётся", "работать в ветке задачи")
        return False
    found, existing = find_mr(op, ctx, branch)
    if not found:
        return False
    if existing:
        op.check("mr-exists", True, f"MR #{existing.get('number')} уже открыт для ветки `{branch}`")
        op.evidence("mr", str(existing.get("html_url", "")), str(existing.get("title", "")))
        return True
    texts = mr_texts(op, args, ctx, branch)
    if texts is None:
        return False
    title, body = texts
    op.change("MR", f"создать: {branch} → {base}")
    if op.dry_run:
        op.note("plan", "info", f"будет создан MR «{title}»: {branch} → {base}")
        return True
    op.guard()
    created = api_call(op, ctx, "POST", "/pulls", body={"head": branch, "base": base, "title": title, "body": body}, expect=(201,))
    if not isinstance(created, dict):
        if created is not None:
            op.blocker("api-unexpected", "ответ создания MR не разобран", "проверить версию сервера Gitea")
        return False
    op.mutated = True
    op.check("mr-created", True, f"MR #{created.get('number')}: {branch} → {base}")
    op.evidence("mr", str(created.get("html_url", "")), title)
    return True


def op_submit(op, args, ctx: dict) -> None:
    """Сдача задачи: коммит изменений (если есть), отправка ветки (если нужно), MR (создать или использовать открытый)."""
    if not op_commit(op, args, ctx) or op.blockers:
        return
    refreshed = repo_state(op)
    if refreshed is not None:
        ctx["state"] = refreshed
    if not op_push(op, args, ctx) or op.blockers:
        return
    op_mr(op, args, ctx)


def verdict_accepted(op, path: str) -> bool:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        op.blocker("verdict-unreadable", f"вердикт PM не прочитан: {error}", "передать файл вердикта")
        return False
    criteria = data.get("criteria") if isinstance(data, dict) else None
    passed = isinstance(criteria, list) and criteria and all(
        isinstance(item, dict) and item.get("verdict") == "passed" for item in criteria)
    if not isinstance(data, dict) or data.get("taskId") != op.task_id or data.get("status") != "accepted" or not passed:
        op.blocker("verdict-not-accepted", "вердикт PM не принят: идентификатор поручения, статус или критерии не совпадают",
                   "получить вердикт PM со всеми пройденными критериями")
        return False
    op.check("verdict", True, f"вердикт PM принят: {len(criteria)} критериев")
    return True


def op_merge(op, args, ctx: dict) -> bool:
    """Слияние MR в базовую ветку: отдельная защищённая операция с подтверждением и вердиктом PM."""
    number = args.mr
    if not number:
        op.blocker("mr-required", "номер MR не задан", "передать `--mr <номер>`")
        return False
    if args.confirm != number:
        op.blocker("confirm-mismatch", f"слияние не подтверждено: ожидается `--confirm {number}`", "повторить с подтверждением номера MR")
        return False
    if not args.verdict:
        op.blocker("verdict-required", "вердикт PM не передан", "передать `--verdict <файл вердикта>`")
        return False
    if not verdict_accepted(op, args.verdict):
        return False
    pull = api_call(op, ctx, "GET", f"/pulls/{number}", expect=(200,))
    if not isinstance(pull, dict):
        if pull is not None:
            op.blocker("api-unexpected", "ответ MR не разобран", "проверить версию сервера Gitea")
        return False
    if pull.get("merged") or pull.get("state") == "merged":
        op.check("merged", True, f"MR #{number} уже слит")
        return True
    if pull.get("state") != "open":
        op.blocker("mr-not-open", f"MR #{number} в состоянии {pull.get('state')}", "проверить состояние MR")
        return False
    head_sha = str((pull.get("head") or {}).get("sha", ""))
    local = (git(op, "rev-parse", "HEAD", label="git-head").stdout or "").strip()
    if not head_sha or head_sha != local:
        op.blocker("head-mismatch", f"голова MR {head_sha[:8]} не совпадает с локальным HEAD {local[:8]}",
                   "получить ветку MR и сверить коммит")
        return False
    if pull.get("mergeable") is False:
        op.blocker("not-mergeable", "MR нельзя слить без конфликтов", "разрешить конфликты в ветке задачи")
        return False
    status = api_call(op, ctx, "GET", f"/commits/{head_sha}/status", expect=(200,))
    if not isinstance(status, dict):
        if status is not None:
            op.blocker("api-unexpected", "ответ статусов коммита не разобран", "проверить версию сервера Gitea")
        return False
    if status.get("state") != "success":
        op.blocker("checks-not-green", f"проверки коммита {head_sha[:8]}: {status.get('state')}", "дождаться зелёных проверок")
        return False
    op.check("checks", True, "все проверки коммита успешны")
    op.change(f"MR #{number}", f"слить в {ctx['base']}")
    if op.dry_run:
        op.note("plan", "info", f"MR #{number} будет слит в `{ctx['base']}`")
        return True
    op.guard()
    merged = api_call(op, ctx, "POST", f"/pulls/{number}/merge", body={"Do": "merge", "head_commit_sha": head_sha}, expect=(200, 204))
    if merged is None:
        return False
    verify = api_call(op, ctx, "GET", f"/pulls/{number}", expect=(200,))
    if not isinstance(verify, dict) or not (verify.get("merged") or verify.get("state") == "merged"):
        op.blocker("merge-unconfirmed", "слияние не подтверждено сервером", "проверить состояние MR")
        return False
    op.mutated = True
    op.check("merged", True, f"MR #{number} слит в `{ctx['base']}`")
    return True


HANDLERS = {"status": op_status, "sync": op_sync, "start": op_start, "check": op_check, "commit": op_commit,
            "push": op_push, "mr": op_mr, "submit": op_submit, "merge": op_merge}


def handle(op, args) -> None:
    """Операции Git: состояние, синхронизация, ветка задачи, проверка перед сдачей."""
    profile = load_profile(op.root)
    # Журнал операции — в состоянии проекта: корень репозитория компонента чужая ветка Git.
    base = Path(profile["project"]) if profile.get("project") else op.root
    if base != op.root:
        task = re.sub(r"[^A-Za-z0-9._-]+", "-", op.task_id) if op.task_id else "local"
        op.log_dir = base / ".harness" / "state" / task / op.name.replace(".", "-")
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
    parser.add_argument("--order", default=None, help="идентификатор продуктового заказа: ветка <тип>/<id>")
    parser.add_argument("--order-type", default="feature", choices=("feature", "reverse"),
                        help="тип заказа для имени ветки")
    parser.add_argument("--message", default=None, help="сообщение коммита (Conventional Commits)")
    parser.add_argument("--message-file", default=None, help="файл с сообщением коммита")
    parser.add_argument("--file", action="append", default=None, help="файл к коммиту (можно повторять; по умолчанию — изменения в границах)")
    parser.add_argument("--title", default=None, help="заголовок MR")
    parser.add_argument("--body", default=None, help="описание MR")
    parser.add_argument("--body-file", default=None, help="файл с описанием MR")
    parser.add_argument("--mr", type=int, default=None, help="номер MR для merge")
    parser.add_argument("--confirm", type=int, default=None, help="подтверждение номера MR для merge")
    parser.add_argument("--verdict", default=None, help="файл вердикта PM для merge")


if __name__ == "__main__":
    raise SystemExit(cli("git", handle, mutating=MUTATING, subcommands=COMMANDS, arguments=arguments, timeout=300.0))
