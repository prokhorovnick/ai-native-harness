#!/usr/bin/env python3
"""Хостинг продукта в Gitea: организация, продуктовый репозиторий, репозитории компонентов, клоны.

Операции:
    org     — создать приватную организацию продукта, если её ещё нет;
    repo    — создать приватный репозиторий в организации, если его ещё нет;
    clone   — клонировать репозиторий в рабочую директорию проекта;
    status  — показать состояние организации и её репозиториев.

Все операции возвращают конверт общего контракта (`automation/contract.py`). Мутирующие операции
требуют идентификатор поручения (`--task-id` или `--task`) и без `--apply` только показывают план.
Значение токена передаётся в окружение команды механизмом секретов (`office-secrets`): в аргументах
и в выводе его нет. Операции идемпотентны: повторный вызов не создаёт дубликаты.

Использование:
    python3 developer-git/scripts/hosting_admin.py org --root . --organization delivery --apply
    python3 developer-git/scripts/hosting_admin.py repo --root . --organization delivery --name product-delivery --apply
    python3 developer-git/scripts/hosting_admin.py clone --root . --organization delivery --name product-delivery --apply
    python3 developer-git/scripts/hosting_admin.py status --root . --organization delivery
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "automation"))
from contract import cli  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from git import project_root  # noqa: E402

SKILL_DIR = Path(__file__).resolve().parent.parent
SECRET_SCRIPTS = Path("skills") / "office" / "office-secrets" / "scripts"
HOSTING = Path(__file__).resolve().parent / "hosting.py"
NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,30}$")
ORG_RE = re.compile(r"^[a-z][a-z0-9-]{1,30}$")
HOST_RE = re.compile(r"^[A-Za-z0-9.-]+(?::\d+)?$")
GIT_ENV = {"GIT_TERMINAL_PROMPT": "0"}
COMMANDS = ("org", "repo", "clone", "status")
MUTATING = ("org", "repo", "clone")


def load_profile(root: Path) -> dict:
    """Профиль проекта: репозиторий, ключ и организация хостинга."""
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
    hosting = data.get("hosting") if isinstance(data.get("hosting"), dict) else {}
    return {"remote": product.get("remote") or "origin", "provider": product.get("provider") or "other",
            "secret": product.get("secret"), "secrets": secrets,
            "organization": hosting.get("organization"), "private": hosting.get("private", True),
            "host": hosting.get("host"), "defaultBranch": product.get("defaultBranch") or "main",
            "profile": data.get("profile"), "project": str(base)}


def api_base_from_remote(op, profile: dict, remote: str) -> str | None:
    """Адрес API Gitea из адреса remote: https://<хост>/api/v1."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from hosting import parse_remote  # noqa: E402
    url = op.run(["git", "--no-optional-locks", "remote", "get-url", remote], label="git-remote", capture=True,
                 env=GIT_ENV)
    if not url.ok:
        op.blocker("remote-unreadable", "не удалось прочитать адрес remote", "проверить настройку remote")
        return None
    parsed = parse_remote((url.stdout or "").strip())
    if parsed is None:
        op.blocker("remote-unparsed", "адрес remote не распознан как репозиторий Gitea",
                   "использовать адрес вида https://<хост>/<владелец>/<репозиторий>")
        return None
    base = parsed["api"]
    return base[: base.index("/api/v1")] + "/api/v1"


def secret_script(op, profile: dict) -> Path | None:
    """Каталог механизма секретов: корень проекта, установленная копия `.opencode/` и корень репозитория."""
    base = Path(profile.get("project") or op.root)
    candidates = []
    for root in (base, op.root):
        candidates.append(root / SECRET_SCRIPTS)
        candidates.append(root / ".opencode" / SECRET_SCRIPTS)
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return None


def secret_prefix(op, profile: dict, name: str | None) -> list[str] | None:
    """Префикс вызова механизма секретов: значение ключа попадает только в окружение команды."""
    if not name:
        op.blocker("secret-unavailable", "ключ доступа к хостингу не задан профилем",
                   "указать `repositories[].secret` в профиле проекта")
        return None
    store = profile["secrets"].get(name)
    directory = secret_script(op, profile)
    script = (directory / ("office-key.mjs" if store == "office" else "project-office-key.mjs")) if directory else None
    if store not in ("office", "project") or script is None or not script.is_file():
        op.blocker("secret-unavailable", f"ключ `{name}` недоступен: хранилище `{store}` или механизм секретов не найдены",
                   "указать секрет репозитория в профиле проекта или настроить механизм `office-secrets`")
        return None
    prefix = ["node", str(script)]
    prefix += ["--as", "developer", "--key", name] if store == "office" else [name]
    return prefix


def api_call(op, profile: dict, base: str, method: str, path: str, body: dict | None = None,
             expect: tuple[int, ...] = (200, 201)) -> tuple[int, object] | None:
    """Запрос к API хостинга через механизм секретов. None — запрос не выполнен."""
    prefix = secret_prefix(op, profile, profile.get("secret"))
    if prefix is None:
        return None
    name = profile["secret"]
    argv = prefix + ["--", sys.executable, "-B", str(HOSTING), "request", "--api-base", base,
                     "--method", method, "--path", path, "--token-env", name,
                     "--expect", ",".join(str(code) for code in expect)]
    if body is not None:
        argv += ["--body-file", str(op.write_private("hosting-body.json", json.dumps(body, ensure_ascii=False)))]
    result = op.run(argv, label=f"hosting-{method.lower()}", capture=True, env=GIT_ENV)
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
    status = int(payload.get("status") or 0)
    return status, payload.get("json") if payload.get("json") is not None else payload.get("text")


def op_org(op, args, profile: dict, base: str) -> None:
    """Создание приватной организации продукта. Повторный вызов — уже созданная."""
    organization = args.organization or profile.get("organization")
    if not organization or not ORG_RE.fullmatch(organization):
        op.blocker("bad-organization", f"имя организации «{organization}» неверено",
                   "использовать строчные латинские буквы, цифры и дефис")
        return
    listed = api_call(op, profile, base, "GET", "/user/orgs?limit=50", expect=(200,))
    if listed is None:
        return
    status, orgs = listed
    if status == 200 and isinstance(orgs, list):
        if any(isinstance(item, dict) and item.get("username") == organization for item in orgs):
            op.check("organization", True, f"организация `{organization}` уже есть")
            return
    if op.dry_run:
        op.note("plan", "info", f"будет создана приватная организация `{organization}`")
        return
    op.guard()
    created = api_call(op, profile, base, "POST", "/orgs",
                       body={"username": organization, "full_name": args.name or organization,
                             "visibility": "private" if profile.get("private", True) else "public"},
                       expect=(201,))
    if created is None:
        return
    code, payload = created
    if code == 409:
        op.check("organization", True, f"организация `{organization}` уже есть")
        return
    if code != 201:
        op.blocker("api-rejected", f"POST /orgs: код {code}: {str(payload)[:300]}",
                   "проверить права ключа: создание организации требует прав администратора")
        return
    op.mutated = True
    op.check("organization", True, f"создана приватная организация `{organization}`")
    op.evidence("organization", str(payload.get("html_url", "")), f"организация {organization}")


def op_repo(op, args, profile: dict, base: str) -> None:
    """Создание приватного репозитория в организации. Повторный вызов — уже созданный."""
    organization = args.organization or profile.get("organization")
    if not organization or not ORG_RE.fullmatch(organization):
        op.blocker("bad-organization", f"имя организации «{organization}» неверено",
                   "использовать строчные латинские буквы, цифры и дефис")
        return
    name = args.name
    if not name or not NAME_RE.fullmatch(name):
        op.blocker("bad-repository-name", f"имя репозитория «{name}» неверено",
                   "использовать строчные латинские буквы, цифры и дефис")
        return
    existing = api_call(op, profile, base, "GET", f"/repos/{organization}/{name}", expect=(200, 404))
    if existing is None:
        return
    code, payload = existing
    if code == 200 and isinstance(payload, dict):
        if payload.get("private") is False:
            op.blocker("repository-public", f"репозиторий `{organization}/{name}` публичный",
                       "сделать репозиторий приватным вручную: публичность SDD не меняет")
            return
        op.check("repository", True, f"репозиторий `{organization}/{name}` уже есть")
        return
    if op.dry_run:
        op.note("plan", "info", f"будет создан приватный репозиторий `{organization}/{name}`")
        return
    op.guard()
    created = api_call(op, profile, base, "POST", f"/orgs/{organization}/repos",
                       body={"name": name, "private": bool(profile.get("private", True)),
                             "auto_init": True, "default_branch": profile["defaultBranch"]},
                       expect=(201,))
    if created is None:
        return
    code, payload = created
    if code == 409:
        op.check("repository", True, f"репозиторий `{organization}/{name}` уже есть")
        return
    if code != 201:
        op.blocker("api-rejected", f"POST /orgs/{organization}/repos: код {code}: {str(payload)[:300]}",
                   "проверить права ключа и имя репозитория")
        return
    op.mutated = True
    op.check("repository", True, f"создан приватный репозиторий `{organization}/{name}`")
    op.evidence("repository", str(payload.get("html_url", "")), f"репозиторий {organization}/{name}")


def op_clone(op, args, profile: dict, base: str) -> None:
    """Клонирование репозитория в рабочую директорию проекта."""
    organization = args.organization or profile.get("organization")
    name = args.name
    if not organization or not ORG_RE.fullmatch(organization) or not name or not NAME_RE.fullmatch(name):
        op.blocker("bad-target", "имя организации или репозитория неверено", "проверить имя репозитория")
        return
    target = (Path(args.path) if args.path else op.root / name).resolve()
    if target.exists() and any(target.iterdir()):
        op.check("clone", True, f"каталог уже есть и непуст: {target}")
        op.note("idempotent", "info", "существующий клон не перезаписан")
        return
    url = f"{base.split('/api/v1')[0]}/{organization}/{name}.git"
    op.change(str(target), f"clone {url}")
    if op.dry_run:
        op.note("plan", "info", f"будет клонирован `{url}` в {target}")
        return
    op.guard()
    prefix = secret_prefix(op, profile, profile.get("secret"))
    if prefix is None:
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    result = op.run(prefix + ["--", "git", "clone", url, str(target)], label="git-clone", capture=True, env=GIT_ENV)
    if not result.ok:
        op.blocker("clone-failed", f"клонирование не выполнено: {(result.error or (result.tail or '').strip())[-300:]}",
                   "проверить доступ к репозиторию и права ключа")
        return
    op.mutated = True
    op.check("clone", True, f"клонирован `{organization}/{name}` в {target}")


def op_status(op, args, profile: dict, base: str) -> None:
    """Состояние организации и её репозиториев."""
    organization = args.organization or profile.get("organization")
    if not organization:
        op.note("organization", "info", "организация не задана профилем")
        return
    listed = api_call(op, profile, base, "GET", "/user/orgs?limit=50", expect=(200,))
    if listed is None:
        return
    status, orgs = listed
    if status == 200 and isinstance(orgs, list):
        found = next((item for item in orgs if isinstance(item, dict) and item.get("username") == organization), None)
        op.check("organization", found is not None,
                 f"организация `{organization}`" + (", приватная" if found and found.get("private") else "")
                 if found else f"организация `{organization}` не найдена среди организаций пользователя")
    repos = api_call(op, profile, base, "GET", f"/orgs/{organization}/repos?limit=100", expect=(200,))
    if repos is None:
        return
    status, items = repos
    if status == 200 and isinstance(items, list):
        for item in items:
            if isinstance(item, dict):
                op.note(f"repo:{item.get('name')}", "info",
                        f"{item.get('full_name')}: приватный={item.get('private')}, ветка={item.get('default_branch')}")
        op.check("repositories", True, f"репозиториев в организации: {len(items)}")


def api_base(op, profile: dict, remote: str) -> str | None:
    """Адрес API Gitea: из адреса remote, а при его отсутствии — из поля хостинга в профиле."""
    url = op.run(["git", "--no-optional-locks", "remote", "get-url", remote], label="git-remote", capture=True,
                 env=GIT_ENV)
    if url.ok and (url.stdout or "").strip():
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from hosting import parse_remote
        parsed = parse_remote((url.stdout or "").strip())
        if parsed is not None:
            # Адрес API — корень сервера: операции организации и репозитория идут от `/api/v1`.
            api = parsed["api"]
            return api[: api.index("/api/v1")] + "/api/v1"
    host = (profile.get("host") or "").strip()
    if host:
        base = host.rstrip("/")
        return base if base.endswith("/api/v1") else base + "/api/v1"
    op.blocker("host-unknown", "не удалось определить адрес Gitea",
               "задать адрес хостинга в профиле проекта или настроить remote репозитория")
    return None


def handle(op, args) -> None:
    profile = load_profile(op.root)
    # Журнал операции — в состоянии проекта: корень репозитория компонента чужая ветка Git.
    base = Path(profile.get("project") or op.root)
    if base != op.root:
        task = re.sub(r"[^A-Za-z0-9._-]+", "-", op.task_id) if op.task_id else "local"
        op.log_dir = base / ".harness" / "state" / task / op.name.replace(".", "-")
    if profile["provider"] != "gitea":
        op.blocker("provider-unsupported", f"хостинг продукта поддержан только для `gitea`, в профиле `{profile['provider']}`",
                   "настроить профиль проекта на Gitea")
        return
    base_url = api_base(op, profile, args.remote or profile["remote"])
    if base_url is None:
        return
    if args.command == "org":
        op_org(op, args, profile, base_url)
    elif args.command == "repo":
        op_repo(op, args, profile, base_url)
    elif args.command == "clone":
        op_clone(op, args, profile, base_url)
    else:
        op_status(op, args, profile, base_url)


def arguments(parser) -> None:
    parser.add_argument("--organization", default=None, help="организация продукта в Gitea")
    parser.add_argument("--name", default=None, help="имя репозитория")
    parser.add_argument("--path", default=None, help="каталог клона")
    parser.add_argument("--remote", default=None, help="имя remote (по умолчанию из профиля проекта)")


if __name__ == "__main__":
    raise SystemExit(cli("hosting", handle, mutating=MUTATING, subcommands=COMMANDS, arguments=arguments, timeout=300.0))
