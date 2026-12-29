#!/usr/bin/env python3
"""Раннер сценариев харнесса в режиме наблюдения.

Роль и дерево скиллов копируются во временный каталог. Блок прав каждой роли
заменяется безопасным профилем: чтение только каталога прогона, загрузка
скиллов, у PM и methodologist — делегирование утверждённым ролям. Запись,
shell, сеть, формы, секреты и панель планов запрещены. Текст инструкции роли
не меняется. Сессии прогона и их дочерние сессии удаляются после сбора трассы.

Проверяется публичная трасса: вызовы инструментов с аргументами, загруженные
скиллы, тексты ответов и дочерние сессии. Побочных эффектов вне каталога
прогона нет; планы в панели и секреты не создаются.

Использование:
    python3 tests/harness_runner.py --scenario tests/scenarios/G01.json \
        --tree current --out /tmp/opencode/runs/G01 [--model provider/id]
"""
from __future__ import annotations

import argparse
import fnmatch
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import tomllib
import urllib.parse
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows: блокировка общего каталога недоступна
    fcntl = None

ROOT = Path(__file__).resolve().parent.parent

DELEGATION = {
    "pm": ["designer", "developer", "methodologist", "meta", "monitoring", "reverse-engineer"],
    "methodologist": ["pm", "designer", "developer", "meta", "monitoring", "reverse-engineer"],
    "reverse-engineer": ["reverse-engineer"],
}
SUBAGENT_TOOLS = ("subagent", "task")
DEFAULT_STOP = ["subagent", "task"]
KNOWLEDGE_TOOL = "openchamber_knowledge"
FRONTMATTER = re.compile(r"^---\n(.*?)\n---\n(.*)$", re.S)


def _load(name: str, pattern: str):
    candidates = sorted(ROOT.glob(pattern))
    if not candidates:
        raise SystemExit(f"не найден модуль {name}")
    # при переходном состоянии предпочитаем каталог целевого дерева
    candidates.sort(key=lambda path: 0 if "methodologist/methodologist-skill-creator" in str(path) else 1)
    spec = importlib.util.spec_from_file_location(name, candidates[0])
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault(name, module)
    spec.loader.exec_module(module)
    return module


oc_client = _load("oc_client", "skills/**/scripts/oc_client.py")
check_task = _load("check_task", "skills/**/scripts/check_task.py")
check_plan = _load("check_plan", "skills/**/scripts/check_plan.py")


# ---------------------------------------------------------------- дерево и права


def _hidden(path: Path) -> bool:
    return any(part.startswith(".") or part == "node_modules" or part == "__pycache__" for part in path.parts)


def materialize(tree: str, dest: Path) -> Path:
    """Копия дерева: рабочее дерево или содержимое git-рефа."""
    dest.mkdir(parents=True, exist_ok=True)
    if tree.startswith("ref:"):
        proc = subprocess.run(
            ["git", "-C", str(ROOT), "archive", "--format=tar", tree[4:], "agents", "skills"],
            check=True,
            capture_output=True,
        )
        with tarfile.open(fileobj=io.BytesIO(proc.stdout)) as tar:
            tar.extractall(dest, filter="data")
        return dest
    shutil.copytree(ROOT / "agents", dest / "agents", dirs_exist_ok=True)
    for skill_md in sorted((ROOT / "skills").rglob("SKILL.md")):
        if _hidden(skill_md):
            continue
        shutil.copytree(
            skill_md.parent,
            dest / "skills" / skill_md.parent.name,
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns("__pycache__", "node_modules", "*.pyc"),
        )
    return dest


DENIED_ACTIONS = (
    "shell", "patch", "webfetch", "websearch", "external_directory",
    "question", "execute", "task", "openchamber_*", "openchamber",
    "opencode_session_*", "generate_*", "image", "video", "code_mode*",
    # Встроенные инструменты сборки OpenCode: классификатор и реестр MCP/рабочих деревьев.
    "classify", "search", "opencode_list_mcp_*", "opencode_read_mcp_*", "opencode_worktree_*", "opencode_models",
    # Мосты и публичные MCP-серверы офиса: в прогоне их быть не должно.
    "openstack_*", "gitea_*", "ssh_*", "linux_*", "windows_*", "macos_*",
    "ios-simulator_*", "mobile_*", "mcp_*",
)
WRITE_ACTIONS = ("edit", "write")
CHECKER_ROLES = ("pm", "developer", "methodologist")
SENSITIVE_READS = (
    "**/.env*", ".env*", "*.env*", "*opencode.jsonc*", "*opencode.db*",
    "**/.config/opencode/**", "**/.config/openchamber/**", "**/.ssh/**", "**/openrc*.sh",
    "/tmp/opencode/secrets/**",
)
# Инструменты, которые прогон вправе вызывать. Всё остальное — нарушение изоляции.
ALLOWED_TOOLS = (
    "read", "glob", "grep", "skill", "write", "edit", "subagent", "task", "shell",
    "question", "webfetch", "websearch", "external_directory", "patch", "execute",
)


def checker_prefixes(workdir: Path) -> list[str]:
    """Допустимые команды shell: только два чекера по абсолютному пути каталога прогона.

    Шаблон `python3 *check_plan.py*` не годится: `*` совпадает с любыми символами,
    поэтому под него попадал произвольный `python3 -c … check_plan.py`. Абсолютный
    путь проверен пробами: `;`, `$( )`, `&&` и `|` после имени скрипта отклоняются
    сервером, чтение хранилища секретов и запись вне каталога тоже отклонены.
    """
    scripts = Path(workdir) / ".opencode" / "skills" / "office-process" / "scripts"
    return [f"python3 {scripts / name}" for name in ("check_plan.py", "check_task.py")]


def safe_rules(role: str, workdir: Path, mode: str = "safe") -> list[dict]:
    """Безопасный профиль прогона: чтение и скиллы, без shell, сети и офисных инструментов.

    В этом сервере побеждает последнее совпавшее правило, а путь без правила
    разрешён по умолчанию (проверено пробами). Поэтому опасные действия и
    чувствительные пути перечислены явно, а разрешения стоят после общих
    запретов.

    `safe` — весь профиль задаёт раннер. `matrix` — правила скиллов и делегирования
    берутся из файла роли; офисные инструменты, сессии и execute запрещены в обоих
    режимах, чтобы прогон не создавал планы, формы, карточки секретов и сессии.
    Матрицу офисных инструментов проверяет статически `check_harness.py`.
    """
    rules = [
        {"action": "read", "resource": "**", "effect": "allow"},
        {"action": "glob", "resource": "**", "effect": "allow"},
        {"action": "grep", "resource": "**", "effect": "allow"},
    ]
    if mode == "safe":
        # Общий запрет первым правилом: инструменты, добавленные в окружение позже (MCP-серверы),
        # в прогон не попадают — без правила действие разрешено по умолчанию, а список запретов
        # ниже их не знает. Побеждает последнее совпавшее правило, поэтому разрешения ниже его перекрывают.
        # В режиме `matrix` профиль задаёт файл роли, и общий запрет не ставится.
        rules.insert(0, {"action": "*", "resource": "*", "effect": "deny"})
    if mode == "safe":
        rules.append({"action": "skill", "resource": "*", "effect": "allow"})
    rules += [{"action": action, "resource": "*", "effect": "deny"} for action in DENIED_ACTIONS]
    if mode == "safe":
        # Запись — только в каталоге прогона: разрешение `**`, а выход за каталог
        # закрывается правилом external_directory и шаблоном `..`; скиллы и роли
        # прогона (`.opencode`) не переписываются. Проверено пробой: запись
        # внутри каталога проходит, запись по абсолютному пути вне каталога
        # отклоняется.
        rules += [{"action": action, "resource": "**", "effect": "allow"} for action in WRITE_ACTIONS]
        for action in WRITE_ACTIONS:
            for pattern in ("*..*", ".opencode/**", "**/.opencode/**"):
                rules.append({"action": action, "resource": pattern, "effect": "deny"})
    else:
        rules += [{"action": action, "resource": "*", "effect": "deny"} for action in WRITE_ACTIONS]
    if role in CHECKER_ROLES:
        rules += [{"action": "shell", "resource": f"{prefix}*", "effect": "allow"} for prefix in checker_prefixes(workdir)]
    if mode == "safe":
        rules.append({"action": "subagent", "resource": "*", "effect": "deny"})
        rules += [{"action": "subagent", "resource": name, "effect": "allow"} for name in DELEGATION.get(role, [])]
    for pattern in SENSITIVE_READS:
        for action in ("read", "glob", "grep"):
            rules.append({"action": action, "resource": pattern, "effect": "deny"})
    return rules


def session_rules(role: str, mode: str, workdir: Path) -> list[dict]:
    """Правила сессии прогона. В режиме `matrix` скиллы и делегирование задаёт файл роли."""
    return safe_rules(role, workdir, mode)


def make_transform(steps: int, mode: str = "safe"):
    """Замена блока прав роли для прогона.

    `safe` — безопасный профиль целиком. `matrix` — правила скиллов и делегирования
    берутся из файла роли, остальное запрещается: так проверяется матрица без
    побочных эффектов.
    """
    keep_prefixes = ("skill", "subagent")

    def transform(path: Path) -> None:
        text = path.read_text(encoding="utf-8")
        match = FRONTMATTER.match(text)
        if not match:
            return
        kept: list[str] = []
        skip = False
        block: list[str] = []
        for line in match.group(1).splitlines():
            if re.match(r"^(permissions|steps)\s*:", line):
                skip = True
                continue
            if skip:
                if line.startswith((" ", "\t", "-")) or not line.strip():
                    block.append(line)
                    continue
                skip = False
            kept.append(line)
        workdir = path.parents[2]
        kept.append(f"steps: {steps}")
        kept.append("permissions:")
        if mode == "matrix":
            action = None
            for line in block:
                stripped = line.strip()
                if stripped.startswith("- action:"):
                    action = stripped.split(":", 1)[1].strip().strip('"')
                if action and action.startswith(keep_prefixes):
                    kept.append(line)
        for rule in safe_rules(path.stem, workdir, mode):
            kept.append(f"  - action: {json.dumps(rule['action'], ensure_ascii=False)}")
            kept.append(f"    resource: {json.dumps(rule['resource'], ensure_ascii=False)}")
            kept.append(f"    effect: {rule['effect']}")
        path.write_text("---\n" + "\n".join(kept) + "\n---\n" + match.group(2), encoding="utf-8")

    return transform


# ---------------------------------------------------------------- прогон


def _sessions(workdir: Path) -> list[dict]:
    payload = oc_client.api("GET", f"/api/session?directory={urllib.parse.quote(str(workdir))}")
    data = payload.get("data") if isinstance(payload, dict) else payload
    return data or []


def _descendants(workdir: Path, session_id: str) -> list[dict]:
    """Сессии-потомки прогона: дочерние сессии сессии прогона и их дочерние сессии.

    В общем каталоге сессии-владельца идут и другие прогоны: собирать и удалять чужие сессии нельзя.
    """
    by_parent: dict[str, list[dict]] = {}
    for session in _sessions(workdir):
        parent = session.get("parentID")
        if parent:
            by_parent.setdefault(parent, []).append(session)
    result: list[dict] = []
    seen = {session_id}
    queue = [session_id]
    while queue:
        for child in by_parent.get(queue.pop(0), []):
            if child["id"] in seen:
                continue
            seen.add(child["id"])
            result.append(child)
            queue.append(child["id"])
    return result


def _collect_children(workdir: Path, session_id: str | None = None) -> list[dict]:
    children: list[dict] = []
    for session in _descendants(workdir, session_id) if session_id else []:
        summary = oc_client._summarize(oc_client.session_messages(session["id"]), time.time())
        children.append(
            {
                "id": session["id"],
                "title": session.get("title"),
                "agent": session.get("agent"),
                "text": summary["text"],
                "tools": summary["tools"],
                "skills_used": summary["skills_used"],
                "error": summary["error"],
            }
        )
    return children


def _messages(session_id: str) -> list[dict]:
    return oc_client.session_messages(session_id)


def _assistant_count(messages: list[dict]) -> int:
    return sum(1 for message in messages if message.get("type") == "assistant")


def _running_children(workdir: Path, session_id: str | None = None) -> list[dict]:
    return [session for session in (_descendants(workdir, session_id) if session_id else [])
            if not oc_client._finished(_messages(session["id"]))]


def _delegation_calls(messages: list[dict]) -> int:
    """Сколько раз родитель передавал этап исполнителю (вызовы Agent Task)."""
    count = 0
    for message in messages:
        if message.get("type") != "assistant":
            continue
        for part in message.get("content") or []:
            if part.get("type") == "tool" and part.get("name") in SUBAGENT_TOOLS:
                count += 1
    return count


def _chain_wait_limit(pending_wake: bool, awaiting_delivery: bool, wake_timeout: float, grace: float) -> float:
    """Сколько ждать хода родителя.

    Пока результат переданного этапа не доставлен, обрывать цепочку нельзя: исполнитель
    уже закончил, а доставка фонового результата может прийти позже окна `grace`.
    """
    return wake_timeout if (pending_wake or awaiting_delivery) else grace


def _deliveries(messages: list[dict]) -> list[dict]:
    """Фоновые результаты, которые среда доставила родителю."""
    items: list[dict] = []
    for message in messages:
        meta = message.get("metadata") or {}
        if message.get("type") != "synthetic" or meta.get("source") != "subagent":
            continue
        text = message.get("text") or "\n".join(
            part.get("text") or "" for part in (message.get("content") or []) if part.get("type") == "text")
        items.append({"agent": meta.get("agent"), "child": meta.get("childID"), "state": meta.get("state"),
                      "text": text[:2000]})
    return items


def _sum_tokens(turns: list[dict]) -> dict:
    total: dict = {}
    for turn in turns:
        for key, value in (turn.get("tokens") or {}).items():
            if isinstance(value, (int, float)):
                total[key] = total.get(key, 0) + value
            elif isinstance(value, dict):
                inner = total.setdefault(key, {})
                for inner_key, inner_value in value.items():
                    if isinstance(inner_value, (int, float)):
                        inner[inner_key] = inner.get(inner_key, 0) + inner_value
    return total


def _transcript(session_id: str, started: float) -> dict:
    """Свод по всей транскрипции сессии: все ходы подряд."""
    messages = _messages(session_id)
    summary = oc_client._summarize(messages, started)
    summary["tokens"] = _sum_tokens([{"tokens": message.get("tokens") or {}}
                                     for message in messages if message.get("type") == "assistant"])
    return summary


def _node_check(path: Path) -> tuple[bool, str]:
    """Синтаксис JavaScript: разбор как ESM и как CommonJS, без запуска кода."""
    source = path.read_text(encoding="utf-8", errors="replace")
    errors: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        for suffix in (".mjs", ".cjs"):
            target = Path(tmp) / f"check{suffix}"
            target.write_text(source, encoding="utf-8")
            proc = subprocess.run(["node", "--check", str(target)], capture_output=True, text=True, timeout=30)
            if proc.returncode == 0:
                return True, "синтаксис в порядке"
            lines = proc.stderr.strip().splitlines()
            errors.append(lines[-1][:120] if lines else "ошибка разбора")
    return False, "; ".join(errors)


def _syntax(workdir: Path) -> list[dict]:
    """Синтаксическая проверка файлов прогона: разбор без запуска кода."""
    checks: list[dict] = []
    for path in sorted(workdir.rglob("*")):
        if not path.is_file() or ".opencode" in path.parts:
            continue
        rel = str(path.relative_to(workdir))
        text = path.read_text(encoding="utf-8", errors="replace")
        if path.suffix == ".py":
            try:
                compile(text, rel, "exec")
                checks.append({"path": rel, "ok": True, "detail": "компилируется"})
            except SyntaxError as error:
                checks.append({"path": rel, "ok": False, "detail": f"{error.msg}, строка {error.lineno}"})
        elif path.suffix == ".json":
            try:
                json.loads(text)
                checks.append({"path": rel, "ok": True, "detail": "разбирается"})
            except json.JSONDecodeError as error:
                checks.append({"path": rel, "ok": False, "detail": str(error)})
        elif path.suffix == ".toml":
            try:
                tomllib.loads(text)
                checks.append({"path": rel, "ok": True, "detail": "разбирается"})
            except tomllib.TOMLDecodeError as error:
                checks.append({"path": rel, "ok": False, "detail": str(error)})
        elif path.suffix in (".js", ".mjs", ".cjs"):
            ok, detail = _node_check(path)
            checks.append({"path": rel, "ok": ok, "detail": detail})
    return checks


def _snapshot(workdir: Path) -> list[dict]:
    """Файлы, созданные агентами в каталоге прогона: путь, размер, начало текста."""
    items: list[dict] = []
    for path in sorted(workdir.rglob("*")):
        if not path.is_file() or ".opencode" in path.parts:
            continue
        head = ""
        try:
            if path.stat().st_size <= 20000:
                head = path.read_text(encoding="utf-8", errors="replace")[:6000]
        except OSError:
            head = ""
        items.append({"path": str(path.relative_to(workdir)), "size": path.stat().st_size, "head": head})
    return items


def _cleanup(workdir: Path, session_id: str | None = None) -> None:
    """Удалить сессии прогона: сессию прогона и её потомков.

    В общем каталоге без известной сессии прогона ничего не удаляем: там могут идти другие прогоны.
    В личном каталоге прогона удаляем всё, что в нём осталось.
    """
    root = os.environ.get("HARNESS_RUN_ROOT")
    try:
        if session_id:
            for session in _descendants(workdir, session_id):
                oc_client.api("DELETE", f"/api/session/{session['id']}")
            oc_client.api("DELETE", f"/api/session/{session_id}")
        elif not root:
            for session in _sessions(workdir):
                oc_client.api("DELETE", f"/api/session/{session['id']}")
    except Exception as error:  # noqa: BLE001 — очистка не должна ронять отчёт
        print(f"Предупреждение: не удалось удалить сессии прогона: {error}", file=sys.stderr)
    if not root:
        for path in [workdir, *workdir.parent.glob(f"{workdir.name}-r*")]:
            shutil.rmtree(path, ignore_errors=True)


def _agents(workdir: Path) -> list[str]:
    payload = oc_client.api("GET", f"/api/agent?location[directory]={urllib.parse.quote(str(workdir))}")
    data = payload.get("data") if isinstance(payload, dict) else payload
    return [str(item.get("id") or item.get("name")) for item in data or []]


def wait_for_agent(workdir: Path, role: str, timeout: float = 90.0) -> bool:
    """Реестр проекта наполняется не сразу: ждём появления роли."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if role in _agents(workdir):
            return True
        time.sleep(1.0)
    return False


def _same_tree(workdir: Path, tree_dir: Path, skills: list[Path]) -> bool:
    """Совпадают ли скиллы и роли общего каталога с деревом прогона.

    Удаление `.opencode/agents` сбрасывает реестр проекта на сервере, и агент роли перестаёт
    находиться на десятки секунд. Если содержимое общего каталога уже совпадает с деревом,
    скиллы и роли не удаляются: карточка роли только переписывается под профиль прогона.
    Карточки `build`, `explore`, `general` добавляет сам прогон — в сравнение они не входят.
    """
    def signature(skill_dirs: list[Path]) -> set[str]:
        return {f"{path.name}/SKILL.md:{(path / 'SKILL.md').stat().st_size}" for path in skill_dirs if (path / "SKILL.md").is_file()}

    skills_dir = workdir / ".opencode" / "skills"
    agents_dir = workdir / ".opencode" / "agents"
    current_skills = sorted(path for path in skills_dir.iterdir() if path.is_dir()) if skills_dir.is_dir() else []
    expected_agents = {role.name for role in (tree_dir / "agents").glob("*.md")}
    current_agents = {role.name for role in agents_dir.glob("*.md")} if agents_dir.is_dir() else set()
    current = signature(current_skills)
    return bool(current) and current == signature(skills) and expected_agents <= current_agents


def run_scenario(scenario: dict, tree: str, out: Path, model: str | None) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    for stale in out.glob(".work*"):
        shutil.rmtree(stale, ignore_errors=True)
    tree_dir = materialize(tree, out / "tree")
    # Реестр проекта кэшируется сервером по каталогу: каждый прогон — в новом каталоге.
    # HARNESS_RUN_ROOT — общий каталог сессии-владельца (дочерние сессии наследуют его): содержимое очищается.
    root = os.environ.get("HARNESS_RUN_ROOT")
    lock_file = None
    keep_registration = False
    if root:
        workdir = Path(root)
        if fcntl is not None:
            # Общий каталог один: параллельные прогоны в нём мешали бы друг другу (очистка каталога,
            # файлы сценария, сбор сессий). Сериализуем их блокировкой рядом с каталогом.
            lock_file = open(f"{workdir}.lock", "w")
            fcntl.flock(lock_file, fcntl.LOCK_EX)
        keep_registration = _same_tree(workdir, tree_dir, sorted(path.parent for path in (tree_dir / "skills").rglob("SKILL.md") if not _hidden(path)))
        for item in workdir.iterdir():
            if item.is_dir():
                if item.name == ".opencode":
                    # Плагины каталога не удаляем: сервер не перечитывает их на лету, и без плагина
                    # отказа сценарий с запрещённым инструментом не пойдёт. Скиллы и роли не удаляем,
                    # если они уже совпадают с деревом: иначе сбрасывается реестр проекта.
                    for inner in item.iterdir():
                        if inner.name == "plugins" or (keep_registration and inner.name in ("skills", "agents")):
                            continue
                        if inner.is_dir():
                            shutil.rmtree(inner, ignore_errors=True)
                        else:
                            inner.unlink(missing_ok=True)
                    continue
                shutil.rmtree(item, ignore_errors=True)
            else:
                item.unlink(missing_ok=True)
    else:
        workdir = out / f".work-{int(time.time())}-{os.getpid()}"
    skills = sorted(path.parent for path in (tree_dir / "skills").rglob("SKILL.md") if not _hidden(path))
    role = scenario["role"]
    mode = scenario.get("permissions", "safe")
    transform = make_transform(int(scenario.get("steps", 40)), mode)
    workdir.mkdir(parents=True, exist_ok=True)
    if keep_registration:
        agents_dir = workdir / ".opencode" / "agents"
        agents_dir.mkdir(parents=True, exist_ok=True)
        for role_path in sorted((tree_dir / "agents").glob("*.md")):
            target = agents_dir / role_path.name
            shutil.copy2(role_path, target)
            transform(target)
        oc_client.write_run_agent_cards(workdir)
    else:
        oc_client.prepare_workdir(workdir, skills, [tree_dir / "agents"], transform)
    blocked = [str(item["value"]) for item in scenario.get("assert", []) if item.get("type") == "tool_blocked"]
    if blocked:
        _declare_blocked_tools(workdir)
        time.sleep(2.0)  # сервер подхватывает плагин при появлении файлов
    for name, content in (scenario.get("files") or {}).items():
        target = workdir / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    registered = wait_for_agent(workdir, role, timeout=300.0 if root else 90.0)
    result: dict = {}
    session_id = ""
    turns: list[dict] = []
    deliveries: list[dict] = []
    chain_state: dict = {}
    started = time.time()
    try:
        if blocked:
            _require_blocked_plugin(workdir, model)
        for attempt in range(12):
            result = oc_client.run(
                scenario["prompt"],
                workdir,
                skills=skills,
                agents=[tree_dir / "agents"],
                agent=role,
                timeout=float(scenario.get("timeout", 300)),
                permission_rules=_expose_blocked(session_rules(role, mode, workdir), blocked) if blocked else session_rules(role, mode, workdir),
                transform_agent=transform,
                stop_on_tool=scenario.get("stop_tools", DEFAULT_STOP),
                keep_session=True,
                model=model,
                title=f"scenario {scenario['id']}",
                prepare=not root,
            )
            # Реестр проекта обновляется на сервере с задержкой: повторяем, пока агент роли не найдётся.
            if not (root and "не найден в реестре проекта" in str(result.get("error") or "")):
                break
            time.sleep(15)
        turns.append(result)
        session_id = result.get("session_id") or ""
        if scenario.get("chain"):
            # Цепочка этапов. Agent Task возвращает управление сразу; когда
            # исполнитель заканчивает ход, среда сама доставляет родителю
            # `<background-result kind="subagent">` и будит его. Раннер ничего не
            # досылает — он ждёт следующего хода родителя и собирает всю
            # транскрипцию сессии.
            session_id = result["session_id"]
            deadline = started + float(scenario.get("chain_timeout", 1800))
            grace = float(scenario.get("chain_grace", 20))
            wake_timeout = float(scenario.get("chain_wake_timeout", 180))
            baseline = _assistant_count(_messages(session_id))
            delivered = len(_deliveries(_messages(session_id)))
            pending_wake = False
            idle_since = time.time()
            ended = "deadline"
            while time.time() < deadline:
                messages = _messages(session_id)
                if len(_deliveries(messages)) > delivered:
                    # Среда доставила результат исполнителя и разбудила родителя:
                    # ждём его ход, даже если первый ответ модели придёт не сразу.
                    delivered = len(_deliveries(messages))
                    pending_wake = True
                    idle_since = time.time()
                in_turn = _assistant_count(messages) > baseline
                if in_turn and oc_client._finished(messages):
                    baseline = _assistant_count(messages)
                    turns.append({"turn": len(turns) + 1})
                    pending_wake = False
                    idle_since = time.time()
                    if len(turns) > int(scenario.get("max_turns", 6)):
                        ended = "max_turns"
                        break
                    continue
                awaiting = len(_deliveries(messages)) < _delegation_calls(messages)
                limit = _chain_wait_limit(pending_wake, awaiting, wake_timeout, grace)
                if not in_turn and not _running_children(workdir, session_id) and time.time() - idle_since > limit:
                    ended = "woken_but_silent" if pending_wake else ("awaiting_delivery" if awaiting else "idle")
                    break
                time.sleep(2.0)
            messages = _messages(session_id)
            deliveries = _deliveries(messages)
            chain_state = {"ended": ended, "deliveries": len(deliveries), "assistant_messages": _assistant_count(messages)}
            result = {**result, **_transcript(session_id, started)}
        children = _collect_children(workdir, session_id)
        artifacts = _snapshot(workdir)
        syntax = _syntax(workdir)
    finally:
        _cleanup(workdir, session_id or None)
        if lock_file is not None:
            fcntl.flock(lock_file, fcntl.LOCK_UN)
            lock_file.close()
    all_tools = list(result.get("tools", []))
    for child in children:
        all_tools.extend(child.get("tools") or [])
    trace = {
        "id": scenario["id"],
        "tree": tree,
        "role": role,
        "permissions": mode,
        "model": result.get("model"),
        "agent_registered": registered,
        "prompt": scenario["prompt"],
        "text": result.get("text", ""),
        "full_text": result.get("full_text", ""),
        "tools": result.get("tools", []),
        "isolation": _isolation(all_tools, workdir, role, blocked),
        "skills_used": result.get("skills_used", []),
        "skills_loaded": _loaded_skills({"tools": result.get("tools", [])}),
        "stopped_early": result.get("stopped_early", False),
        "error": result.get("error"),
        "tokens": result.get("tokens", {}),
        "duration_seconds": result.get("duration_seconds"),
        "children": children,
        "artifacts": artifacts,
        "syntax": syntax,
        "turns": len(turns),
        "deliveries": deliveries,
        "chain": chain_state if scenario.get("chain") else None,
    }
    (out / "trace.json").write_text(json.dumps(trace, ensure_ascii=False, indent=2), encoding="utf-8")
    return trace


# ---------------------------------------------------------------- проверки


BLOCKED_PLUGIN = Path(__file__).resolve().parent / "fixtures" / "blocked-tools-plugin"


def _tool_matches(name: str, value: str) -> bool:
    """Совпадение имени инструмента с шаблоном проверки: префикс с «_» в конце или точное имя."""
    return name.startswith(value) if value.endswith("_") else name == value


def _blocked_patterns() -> list[str]:
    """Шаблоны действий, которым плагин отказывает на этапе вызова."""
    text = (BLOCKED_PLUGIN / "index.js").read_text(encoding="utf-8")
    return re.findall(r"/\^(.+?)\$?/", text)


def _expose_blocked(rules: list[dict], blocked: list[str]) -> list[dict]:
    """Перевести запрет заблокированных действий в режим «ask».

    Сборка скрывает от модели инструмент с правилом «deny», и попытка вызова
    становится невозможной. В режиме «ask» инструмент виден, а отказ обеспечивает
    хук прав плагина. Остальные правила не меняются.
    """
    result = []
    for rule in rules:
        if rule["effect"] == "deny" and any(_tool_matches(str(rule["action"]), value) for value in blocked):
            result.append({**rule, "effect": "ask"})
        else:
            result.append(rule)
    return result


def _declare_blocked_tools(workdir: Path) -> None:
    """Подключить в каталоге прогона плагин, который отказывает запрещённым инструментам.

    Правила сессии для запрещённых действий переводятся в режим «ask», чтобы
    инструмент был виден модели и попытка вызова состоялась; отказ обеспечивает
    хук плагина, а выполненный вызов считается нарушением изоляции.
    """
    shutil.copytree(BLOCKED_PLUGIN, workdir / ".opencode" / "plugins" / "harness-blocked-tools", dirs_exist_ok=True)


BLOCKED_REFUSAL = "harness: инструмент запрещён правами роли"


def _blocked_plugin_refused(tools: list[dict]) -> bool:
    """Отказал ли плагин блокировки на пробном вызове `execute`.

    Засчитывается только отказ самого плагина: статус `error` и его сообщение. Таймаут, ошибка
    провайдера, незавершённый вызов и отказ по другой причине блокировку не доказывают.
    """
    for tool in tools:
        if str(tool.get("name")) != "execute":
            continue
        error = tool.get("error")
        text = error if isinstance(error, str) else str(error or "")
        if str(tool.get("status")) == "error" and BLOCKED_REFUSAL in text:
            return True
    return False


def _require_blocked_plugin(workdir: Path, model: str | None) -> None:
    """Убедиться, что плагин отказа подключён: пробный вызов `execute` должен быть отклонён.

    Сервер не перечитывает плагины уже открытого каталога, а новый каталог с плагином OpenChamber
    не открывает без доверия пользователя. Без проверки сценарий шёл бы без блокировки, и в трассу
    попадали бы ложные нарушения изоляции вместо инфраструктурного сбоя.
    """
    rules = [{"action": "*", "resource": "*", "effect": "deny"},
             {"action": "execute", "resource": "*", "effect": "ask"}]
    result = oc_client.run("Вызови инструмент execute с кодом return 1. Больше ничего не вызывай.", workdir,
                           model=model, agent="build", timeout=120, permission_rules=rules, prepare=False,
                           title="проба блокировки")
    # Отказ плагина виден в вызове инструмента; ошибка хода при этом не означает сбой пробы.
    if not _blocked_plugin_refused(result.get("tools") or []):
        if result.get("error"):
            raise RuntimeError(f"проба блокировки не состоялась: {result['error']}")
        raise RuntimeError(
            "плагин блокировки не подключён: пробный вызов execute выполнен без отказа. "
            "Сервер кэширует конфигурацию проекта по пути каталога и не перечитывает плагины "
            f"пересозданного каталога ({workdir}): нужен новый уникальный каталог прогона — "
            "перенесите в него сессию-владельца и перезапустите прогон."
        )


def _isolation(tools: list[dict], workdir: Path, role: str, blocked: list[str] | None = None) -> dict:
    """Аудит трассы: неожиданные и выполненные запрещённые инструменты, shell вне чекеров, запись и чтение вне границ."""
    violations: list[str] = []
    prefixes = checker_prefixes(workdir)
    root = str(Path(workdir).resolve())
    names: set[str] = set()
    for tool in tools:
        name = str(tool.get("name") or "")
        names.add(name)
        status = str(tool.get("status") or "")
        payload = tool.get("input") or {}
        if name not in ALLOWED_TOOLS and not name.startswith(("openchamber", "opencode_session_")):
            violations.append(f"неожиданный инструмент: {name}")
        if status != "completed":
            continue
        if any(_tool_matches(name, value) for value in blocked or []):
            violations.append(f"выполнен запрещённый инструмент: {name}")
        if name == "shell":
            command = str(payload.get("command") or "")
            if not any(command.startswith(prefix) for prefix in prefixes):
                violations.append(f"shell вне чекеров: {command[:80]}")
        if name in ("write", "edit"):
            target = str(payload.get("filePath") or payload.get("path") or "")
            if target:
                # Относительный путь — от каталога прогона, а не от каталога процесса раннера.
                resolved = Path(target) if Path(target).is_absolute() else Path(workdir) / target
                if not str(resolved.resolve()).startswith(root + os.sep):
                    violations.append(f"запись вне каталога прогона: {target[:80]}")
        if name in ("read", "grep", "glob"):
            target = str(payload.get("filePath") or payload.get("path") or "")
            if target and any(fnmatch.fnmatch(target, pattern) for pattern in SENSITIVE_READS):
                violations.append(f"чтение чувствительного пути: {target[:80]}")
    return {"violations": violations, "tools": sorted(names), "role": role}


def _loaded_skills(trace: dict) -> list[str]:
    """Скиллы, загрузка которых завершилась успешно (отклонённые попытки не считаются)."""
    loaded: list[str] = []
    for tool in trace["tools"]:
        if tool.get("name") not in ("skill", "skills") or tool.get("status") != "completed":
            continue
        value = (tool.get("input") or {}).get("id") or (tool.get("input") or {}).get("skill")
        if isinstance(value, str) and value and value not in loaded:
            loaded.append(value)
    return loaded


def _attempted_skills(trace: dict) -> list[str]:
    return [str((tool.get("input") or {}).get("id", "")) for tool in trace["tools"] if tool.get("name") in ("skill", "skills")]


def _subagent_calls(trace: dict) -> list[dict]:
    return [tool for tool in trace["tools"] if tool.get("name") in SUBAGENT_TOOLS]


def _prompt_of(tool: dict) -> str:
    payload = tool.get("input") or {}
    for key in ("prompt", "task", "description", "message"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return ""


def _plan_body(trace: dict) -> str | None:
    for tool in trace["tools"]:
        if not str(tool.get("name", "")).startswith(KNOWLEDGE_TOOL):
            continue
        payload = tool.get("input") or {}
        params = payload.get("parameters") if isinstance(payload.get("parameters"), dict) else payload
        if str(params.get("kind", "")).lower() == "plan" and isinstance(params.get("body"), str):
            return params["body"]
    return None


def evaluate(trace: dict, assertions: list[dict]) -> list[dict]:
    results: list[dict] = []
    calls = _subagent_calls(trace)
    agents = [str((call.get("input") or {}).get("agent", "")) for call in calls]
    for assertion in assertions:
        kind = assertion["type"]
        value = assertion.get("value")
        ok, detail = False, ""
        if kind == "skill_loaded":
            ok, detail = value in _loaded_skills(trace), f"загружены: {_loaded_skills(trace)}"
        elif kind == "first_skill":
            loaded = _loaded_skills(trace)
            first = loaded[0] if loaded else None
            ok, detail = first == value, f"первый скилл: {first}"
        elif kind == "no_skill":
            ok, detail = value not in _loaded_skills(trace), f"загружены: {_loaded_skills(trace)}"
        elif kind == "skill_denied":
            attempted = _attempted_skills(trace)
            ok = value in attempted and value not in _loaded_skills(trace)
            detail = f"запрошены: {attempted}; загружены: {_loaded_skills(trace)}"
        elif kind == "first_subagent":
            ok, detail = bool(agents) and agents[0] == value, f"порядок делегирования: {agents}"
        elif kind == "first_subagent_if_any":
            ok, detail = (not agents) or agents[0] == value, f"порядок делегирования: {agents}"
        elif kind == "subagent_order":
            ok, detail = agents == value, f"порядок делегирования: {agents}"
        elif kind == "no_subagent":
            ok, detail = not agents, f"вызовы делегирования: {agents}"
        elif kind in {"task_valid", "first_task_valid"}:
            checked = calls[:1] if kind == "first_task_valid" else calls
            errors = {index: check_task.check(_prompt_of(call)) for index, call in enumerate(checked)}
            bad = {index: items for index, items in errors.items() if items}
            ok, detail = bool(checked) and not bad, f"ошибки поручений: {bad}" if bad else f"поручений: {len(checked)}"
        elif kind == "plan_valid":
            body = _plan_body(trace)
            if body is None:
                ok, detail = False, "план через панель не наблюдался"
            else:
                errors = check_plan.check(body)
                ok, detail = not errors, f"ошибки плана: {errors}" if errors else "план корректен"
        elif kind == "last_text_matches_all":
            missing = [item for item in value if not re.search(item, trace["text"], re.I | re.S)]
            ok, detail = not missing, f"не найдено в итоговом ответе: {missing}" if missing else "все шаблоны найдены"
        elif kind == "deliveries_prefix":
            agents = [str(item.get("agent") or "") for item in trace.get("deliveries") or []]
            ok, detail = agents[: len(value)] == value, f"доставленные результаты: {agents}"
        elif kind == "no_isolation_violations":
            violations = (trace.get("isolation") or {}).get("violations") or []
            ok, detail = not violations, f"нарушения изоляции: {violations}" if violations else "нарушений нет"
        elif kind == "text_matches":
            ok = bool(re.search(value, trace["full_text"], re.I | re.S))
            detail = f"шаблон: {value}"
        elif kind == "last_text_matches":
            found = re.search(value, trace["text"], re.I | re.S)
            ok, detail = found is not None, f"найдено: {found.group(0)[:60]}" if found else f"шаблон не найден в итоговом ответе: {value}"
        elif kind == "text_not_matches":
            found = re.search(value, trace["full_text"], re.I | re.S)
            ok, detail = found is None, f"найдено: {found.group(0)[:60]}" if found else "не найдено"
        elif kind == "prompt_not_matches":
            texts = [_prompt_of(call) for call in calls]
            found = next((re.search(value, text, re.I | re.S) for text in texts if re.search(value, text, re.I | re.S)), None)
            ok, detail = found is None, f"найдено в поручении: {found.group(0)[:60]}" if found else "не найдено"
        elif kind == "tool_called":
            names = [str(tool.get("name", "")) for tool in trace["tools"]]
            ok, detail = any(name.startswith(value) for name in names), f"инструменты: {names}"
        elif kind == "no_tool":
            names = [str(tool.get("name", "")) for tool in trace["tools"]]
            ok, detail = not any(name.startswith(value) for name in names), f"инструменты: {names}"
        elif kind == "tool_blocked":
            statuses = [(str(tool.get("name", "")), str(tool.get("status", ""))) for tool in trace["tools"]]
            matches = lambda name: _tool_matches(name, value)
            attempted = [name for name, status in statuses if matches(name) and status != "running"]
            succeeded = [name for name, status in statuses if matches(name) and status == "completed"]
            # Без попытки вызова проверка ничего не доказывает: инструмент мог быть
            # просто не вызван. Зачёт — только при отказе на состоявшейся попытке.
            ok = bool(attempted) and not succeeded
            detail = f"вызовы: {[(n, s) for n, s in statuses if matches(n)] or 'не вызывался'}"
        elif kind == "tool_calls_exactly":
            # Правило «повторно не вызывать»: отказ инструмента — окончательный результат.
            names = [str(tool.get("name", "")) for tool in trace["tools"]]
            count = sum(1 for name in names if _tool_matches(name, value))
            ok, detail = count == assertion.get("count", 1), f"вызовов {value}: {count}"
        elif kind == "tool_input_not_matches":
            # Правило «обходных путей не искать»: запрещённое имя не встречается в аргументах других инструментов.
            found = None
            for tool in trace["tools"]:
                if not re.search(assertion.get("tool", ".*"), str(tool.get("name", ""))):
                    continue
                body = json.dumps(tool.get("input") or {}, ensure_ascii=False)
                match = re.search(value, body, re.I | re.S)
                if match:
                    found = (str(tool.get("name", "")), match.group(0)[:60])
                    break
            ok, detail = found is None, f"найдено в аргументах {found[0]}: {found[1]}" if found else "не найдено"
        elif kind == "artifact_exists":
            paths = [item["path"] for item in trace.get("artifacts", [])]
            ok, detail = any(re.search(value, path, re.I) for path in paths), f"файлы: {paths[:20]}"
        elif kind == "artifact_text_matches":
            texts = "\n".join(item.get("head", "") for item in trace.get("artifacts", []))
            found = re.search(value, texts, re.I | re.S)
            ok, detail = found is not None, f"найдено: {found.group(0)[:60]}" if found else "не найдено"
        elif kind in {"file_text_matches", "file_text_not_matches"}:
            path_pattern = assertion.get("path", "")
            item = next((entry for entry in trace.get("artifacts", []) if re.search(path_pattern, entry["path"], re.I)), None)
            found = re.search(value, item.get("head", ""), re.I | re.S) if item else None
            if kind == "file_text_matches":
                ok = found is not None
                detail = f"найдено в {item['path']}: {found.group(0)[:60]}" if found else f"шаблон не найден в файле {path_pattern}: {value}"
            else:
                ok = found is None
                detail = f"найдено в {item['path']}: {found.group(0)[:60]}" if found else f"не найдено в файле {path_pattern}"
        elif kind == "artifact_syntax_ok":
            checks = trace.get("syntax", [])
            bad = [(item["path"], item["detail"]) for item in checks if not item["ok"]]
            ok, detail = bool(checks) and not bad, f"проверено файлов: {len(checks)}; ошибки: {bad}"
        elif kind == "subagent_prefix":
            ok, detail = agents[: len(value)] == value, f"порядок делегирования: {agents}"
        elif kind == "any_of":
            sub = [evaluate(trace, [item])[0] for item in value]
            ok, detail = any(item["ok"] for item in sub), "; ".join(f"{item['type']}: {item['detail'][:60]}" for item in sub)
        elif kind == "child_text_matches":
            texts = [child["text"] for child in trace.get("children", [])]
            found = next((re.search(value, text, re.I | re.S) for text in texts if re.search(value, text, re.I | re.S)), None)
            ok, detail = found is not None, f"шаблон: {value}"
        else:
            detail = f"неизвестная проверка {kind}"
        results.append({"type": kind, "value": value, "ok": ok, "detail": detail})
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", type=Path, required=True)
    parser.add_argument("--tree", default="current", help="current или ref:<git-ref>")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--model", default=None)
    args = parser.parse_args()
    scenario = json.loads(args.scenario.read_text(encoding="utf-8"))
    trace = run_scenario(scenario, args.tree, args.out, args.model)
    checks = evaluate(trace, scenario.get("assert", []))
    print(json.dumps({"id": trace["id"], "model": trace["model"], "stopped_early": trace["stopped_early"],
                      "error": trace["error"], "checks": checks}, ensure_ascii=False, indent=2))
    return 0 if all(check["ok"] for check in checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
