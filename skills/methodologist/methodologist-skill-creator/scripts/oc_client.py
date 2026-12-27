#!/usr/bin/env python3
"""Клиент сервера OpenCode: создать сессию, выполнить промпт, забрать транскрипт.

Заменяет вызов CLI `claude -p` из upstream-скилла: в офисе модель доступна через
HTTP-сервер OpenCode, который поднимает OpenChamber рядом с сессией агента.

Сервер и пароль ищутся так:
  1. OPENCODE_SERVER_URL / OPENCODE_SERVER_PORT — явная настройка;
  2. процесс `opencode-server` (или `serve.mjs serve`) — порт из его аргументов;
  3. пароль: OPENCODE_SERVER_PASSWORD или OPENCODE_PASSWORD в окружении агента,
     иначе — в окружении процесса сервера.

Только стандартная библиотека: в образе офиса нет ни PyYAML, ни claude-клиента.
"""

from __future__ import annotations

import base64
import errno
import json
import os
import re
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

DEFAULT_SERVER_URL = "http://127.0.0.1:4096"
SERVER_PROCESS_NAMES = ("opencode", "opencode-server", "serve.mjs")
_SERVER_URL_CACHE: str | None = None


class OcError(RuntimeError):
    """Сбой обращения к серверу OpenCode."""


# ---------------------------------------------------------------- сервер и пароль


def _is_server_cmdline(cmdline: str) -> bool:
    """Сервер ли это: имя исполняемого файла или первого аргумента."""
    parts = [part for part in cmdline.split("\0") if part]
    if not parts:
        return False
    names = {os.path.basename(parts[0]).lower()}
    if len(parts) > 1:
        names.add(os.path.basename(parts[1]).lower())
    return any(name in SERVER_PROCESS_NAMES for name in names)


def _server_pids() -> list[int]:
    """PID процессов сервера OpenCode (совпадение по имени исполняемого файла)."""
    pids: list[int] = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            cmdline = (entry / "cmdline").read_bytes().decode("utf-8", "replace")
        except OSError:
            continue
        if _is_server_cmdline(cmdline):
            pids.append(int(entry.name))
    return pids


def _listening_ports(pid: int) -> list[int]:
    """Слушающие TCP-порты процесса (по его сокетам в /proc)."""
    inodes: set[str] = set()
    try:
        entries = list(Path(f"/proc/{pid}/fd").iterdir())
    except OSError:
        return []
    for entry in entries:
        try:
            target = os.readlink(entry)
        except OSError:
            continue
        if target.startswith("socket:[") and target.endswith("]"):
            inodes.add(target[8:-1])
    if not inodes:
        return []
    ports: set[int] = set()
    for table in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            lines = Path(table).read_text().splitlines()[1:]
        except OSError:
            continue
        for line in lines:
            fields = line.split()
            if len(fields) < 10 or fields[3] != "0A" or fields[9] not in inodes:
                continue
            _, _, port = fields[1].rpartition(":")
            try:
                ports.add(int(port, 16))
            except ValueError:
                continue
    return sorted(ports)


def _server_port_from_processes() -> int | None:
    """Порт сервера: --port в cmdline, иначе слушающий сокет процесса."""
    for pid in _server_pids():
        try:
            cmdline = (Path("/proc") / str(pid) / "cmdline").read_bytes().decode("utf-8", "replace")
        except OSError:
            continue
        parts = cmdline.split("\0")
        for index, part in enumerate(parts):
            if part == "--port" and index + 1 < len(parts):
                try:
                    return int(parts[index + 1])
                except ValueError:
                    continue
            if part.startswith("--port="):
                try:
                    return int(part.split("=", 1)[1])
                except ValueError:
                    continue
    for pid in _server_pids():
        ports = _listening_ports(pid)
        if ports:
            return ports[0]
    return None


def _info_ok(url: str) -> bool:
    try:
        request = urllib.request.Request(url + "/api/info", headers={"Authorization": _auth_header()})
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status == 200
    except Exception:  # noqa: BLE001 — перебор кандидатов: любая ошибка значит «не тот адрес»
        return False


def server_url() -> str:
    """Адрес сервера OpenCode: переменные окружения, затем процесс и его сокет."""
    global _SERVER_URL_CACHE
    if _SERVER_URL_CACHE:
        return _SERVER_URL_CACHE
    url = os.environ.get("OPENCODE_SERVER_URL")
    if url:
        _SERVER_URL_CACHE = url.rstrip("/")
        return _SERVER_URL_CACHE
    port = os.environ.get("OPENCODE_SERVER_PORT")
    candidates: list[int] = []
    if port:
        candidates.append(int(port))
    discovered = _server_port_from_processes()
    if discovered:
        candidates.append(discovered)
    for candidate in candidates:
        base = f"http://127.0.0.1:{candidate}"
        if _info_ok(base):
            _SERVER_URL_CACHE = base
            return base
    _SERVER_URL_CACHE = DEFAULT_SERVER_URL
    return _SERVER_URL_CACHE


def server_password() -> str | None:
    """Пароль сервера OpenCode (Basic-аутентификация).

    Сначала читается окружение самого работающего сервера: при перезапуске управляемого
    экземпляра пароль может смениться, а у долгого прогона в окружении остаётся прежний.
    """
    for pid in _server_pids():
        try:
            raw = (Path("/proc") / str(pid) / "environ").read_bytes().decode("utf-8", "replace")
        except OSError:
            continue
        for item in raw.split("\0"):
            if item.startswith("OPENCODE_SERVER_PASSWORD="):
                return item.split("=", 1)[1]
    for name in ("OPENCODE_SERVER_PASSWORD", "OPENCODE_PASSWORD"):
        value = os.environ.get(name)
        if value:
            return value
    return None


def _auth_header() -> str:
    password = server_password()
    if not password:
        raise OcError(
            "Не найден пароль сервера OpenCode. Задай OPENCODE_SERVER_PASSWORD "
            "в окружении или запусти скилл из сессии OpenCode (пароль там есть)."
        )
    return "Basic " + base64.b64encode(f"opencode:{password}".encode()).decode()


# ---------------------------------------------------------------- HTTP


def _build_request(url: str, method: str, data: bytes | None) -> urllib.request.Request:
    request = urllib.request.Request(url, data=data, method=method)
    request.add_header("Authorization", _auth_header())
    if data is not None:
        request.add_header("Content-Type", "application/json")
    return request


def _read(url: str, method: str, data: bytes | None, timeout: float) -> str:
    with urllib.request.urlopen(_build_request(url, method, data), timeout=timeout) as response:
        return response.read().decode()


def api(method: str, path: str, body: dict | None = None, timeout: float = 300) -> dict:
    """Запрос к API сервера OpenCode. Возвращает тело ответа.

    Если соединение отклонено, адрес сервера переоткрывается и запрос повторяется один раз:
    управляемый экземпляр OpenCode может быть перезапущен на другом порту, а длинный прогон
    держит адрес в кеше процесса. Повтор возможен только при отказе соединения — запрос
    до сервера не дошёл; таймаут чтения не повторяется, чтобы не дублировать отправку.
    """
    global _SERVER_URL_CACHE
    data = json.dumps(body).encode() if body is not None else None
    url = server_url() + path
    try:
        raw = _read(url, method, data, timeout)
    except urllib.error.HTTPError as error:
        detail = error.read().decode(errors="replace")[:400]
        raise OcError(f"{method} {path} → HTTP {error.code}: {detail}") from error
    except urllib.error.URLError as error:
        refused = isinstance(error.reason, OSError) and error.reason.errno in (errno.ECONNREFUSED, errno.ECONNRESET)
        if not refused or os.environ.get("OPENCODE_SERVER_URL"):
            raise OcError(f"{method} {path} → сервер недоступен ({server_url()}): {error.reason}") from error
        _SERVER_URL_CACHE = None
        retry = server_url() + path
        if retry == url:
            raise OcError(f"{method} {path} → сервер недоступен ({server_url()}): {error.reason}") from error
        try:
            raw = _read(retry, method, data, timeout)
        except urllib.error.HTTPError as error2:
            detail = error2.read().decode(errors="replace")[:400]
            raise OcError(f"{method} {path} → HTTP {error2.code}: {detail}") from error2
        except urllib.error.URLError as error2:
            raise OcError(f"{method} {path} → сервер недоступен ({server_url()}): {error2.reason}") from error2
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except json.JSONDecodeError as error:
        raise OcError(f"{method} {path} → ответ не JSON: {raw[:200]}") from error


# ---------------------------------------------------------------- родитель сессий прогона


def run_parent_id(workdir: Path) -> str | None:
    """Родитель сессий прогона. Дочерняя сессия наследует каталог родителя.

    По умолчанию прогон создаёт только дочерние сессии: родитель — `HARNESS_RUN_PARENT_ID` или сессия
    агента `OPENCODE_SESSION_ID`; каталог прогона обязан совпадать с каталогом родителя, иначе скиллы
    и роли прогона не попадут в сессию. `HARNESS_RUN_SESSIONS=separate` — отдельные сессии в своих каталогах.
    """
    if os.environ.get("HARNESS_RUN_SESSIONS") == "separate":
        return None
    parent = os.environ.get("HARNESS_RUN_PARENT_ID") or os.environ.get("OPENCODE_SESSION_ID")
    if not parent:
        raise OcError("Не найдена родительская сессия (HARNESS_RUN_PARENT_ID или OPENCODE_SESSION_ID): прогон создаёт только дочерние сессии.")
    info = api("GET", f"/api/session/{parent}")
    info = info.get("data") or info
    parent_dir = (info.get("location") or {}).get("directory")
    if parent_dir and Path(parent_dir).resolve() != workdir.resolve():
        raise OcError(
            f"Каталог прогона {workdir} не совпадает с каталогом родительской сессии {parent_dir}: "
            "дочерняя сессия наследует каталог родителя."
        )
    return parent


# ---------------------------------------------------------------- сессии


def current_session() -> dict | None:
    """Сессия, в которой запущен агент: её модель и каталог."""
    session_id = os.environ.get("OPENCODE_SESSION_ID")
    if not session_id:
        return None
    try:
        payload = api("GET", f"/api/session/{session_id}")
    except OcError:
        return None
    return payload.get("data") or payload


def default_model() -> str | None:
    """Модель текущей сессии в виде `provider/id` — на ней заказчик работает."""
    explicit = os.environ.get("OPENCODE_MODEL")
    if explicit:
        return explicit
    session = current_session()
    if session:
        model = session.get("model") or {}
        provider = model.get("providerID")
        model_id = model.get("id")
        if provider and model_id:
            return f"{provider}/{model_id}"
    return None


def split_model(model: str) -> tuple[str, str]:
    provider, _, model_id = model.partition("/")
    if not provider or not model_id:
        raise OcError(f"Модель должна быть вида provider/id, получено: {model}")
    return provider, model_id


# ---------------------------------------------------------------- рабочий каталог


RUN_AGENT_MODES = {"build": "primary", "explore": "subagent", "general": "subagent"}


def write_run_agent_cards(workdir: Path, model: str | None = None) -> None:
    """Карточки агентов каталога прогона.

    Карточка каталога прогона перекрывает глобальную карточку оператора того же имени. С моделью прогона
    в карточках дочерние агенты (`explore`, `general`) идут на модель прогона без правки глобальной
    конфигурации: карточка без поля `model` модель глобального реестра не снимает.
    """
    agents_dir = workdir / ".opencode" / "agents"
    agents_dir.mkdir(parents=True, exist_ok=True)
    for name, mode in RUN_AGENT_MODES.items():
        front = f"---\nmode: {mode}\n" + (f"model: {model}\n" if model else "") + "---\n"
        (agents_dir / f"{name}.md").write_text(front, encoding="utf-8")


def prepare_workdir(
    workdir: Path,
    skills: list[Path] | None = None,
    agents: list[Path] | None = None,
    transform_agent=None,
) -> Path:
    """Готовит каталог прогона: копирует скиллы в `.opencode/skills/<имя>/`,
    роли агентов — в `.opencode/agents/`.

    Копия нужна, чтобы в прогоне был виден ровно проверяемый скилл: остальные
    скиллы харнесса иначе подмешиваются в результат и портят замер. Роли
    копируются, когда проверяется агент: у него свой состав скиллов и свои
    правила, а роль `mode: all` доступна прогону как субагент.

    `transform_agent(path)` вызывается для каждой скопированной роли: прогон
    может заменить блок прав на безопасный профиль, не меняя текст инструкции.

    В каталог прогона также кладутся карточки `build`, `explore`, `general`
    (`write_run_agent_cards`); модель прогона в них задаёт `run()`.
    """
    workdir = Path(workdir).expanduser().resolve()
    workdir.mkdir(parents=True, exist_ok=True)
    for skill in skills or []:
        skill = Path(skill).expanduser().resolve()
        target = workdir / ".opencode" / "skills" / skill.name
        if target.exists():
            shutil.rmtree(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(skill, target)
    for agent_dir in agents or []:
        agent_dir = Path(agent_dir).expanduser().resolve()
        target_dir = workdir / ".opencode" / "agents"
        target_dir.mkdir(parents=True, exist_ok=True)
        for role in sorted(agent_dir.glob("*.md")):
            target = target_dir / role.name
            shutil.copy2(role, target)
            if transform_agent is not None:
                transform_agent(target)
    write_run_agent_cards(workdir)
    return workdir


# ---------------------------------------------------------------- права


DENIED_ACTIONS = (
    "shell", "patch", "webfetch", "websearch", "external_directory",
    "question", "execute", "task", "subagent", "openchamber_*", "openchamber",
    "opencode_session_*", "generate_*", "image", "video", "code_mode*",
    # Встроенные инструменты сборки OpenCode: классификатор и реестр MCP/рабочих деревьев.
    "classify", "search", "opencode_list_mcp_*", "opencode_read_mcp_*", "opencode_worktree_*", "opencode_models",
    # Мосты и публичные MCP-серверы офиса: в прогоне их быть не должно.
    "openstack_*", "gitea_*", "ssh_*", "linux_*", "windows_*", "macos_*",
    "ios-simulator_*", "mobile_*", "mcp_*",
)


def permissions_for(profile: str, workdir: Path) -> list[dict]:
    """Набор правил прав для прогона.

    Имена действий — как их видит OpenCode: `shell`, `edit`, `write`, `read`, `subagent`, `webfetch`,
    `websearch`, `question`, `external_directory`, `execute`, имена инструментов плагинов (`openchamber*`,
    `opencode_session_*`).

    read-only — прогон ничего не меняет (замер срабатывания описания);
    skill-only — разрешена только загрузка скиллов: измеряется выбор скилла, без чтения файлов;
    workdir — править можно только внутри каталога прогона;
    full — права агента без добавления.

    Опасные действия перечислены явно: путь без правила в этом сервере разрешён по умолчанию.
    Офисные инструменты, создание сессий и `execute` запрещены во всех профилях прогона, чтобы прогон
    не создавал сессии, планы, формы и карточки секретов (состав — как `DENIED_ACTIONS` в `tests/harness_runner.py`).
    """
    if profile == "full":
        return []
    if profile == "skill-only":
        # Только выбор скилла: модель не читает файлы и не вызывает инструменты, прогон заканчивается на решении.
        # Побеждает последнее совпавшее правило: общий запрет стоит первым, разрешение скиллов — после него.
        return [
            {"action": "*", "resource": "*", "effect": "deny"},
            {"action": "skill", "resource": "*", "effect": "allow"},
        ]
    rules: list[dict] = [
        {"action": "read", "resource": "*", "effect": "allow"},
        {"action": "glob", "resource": "*", "effect": "allow"},
        {"action": "grep", "resource": "*", "effect": "allow"},
        {"action": "skill", "resource": "*", "effect": "allow"},
    ]
    rules += [{"action": action, "resource": "*", "effect": "deny"} for action in DENIED_ACTIONS]
    if profile == "read-only":
        rules += [{"action": action, "resource": "*", "effect": "deny"} for action in ("edit", "write")]
    else:
        rules += [{"action": action, "resource": "**", "effect": "allow"} for action in ("edit", "write")]
        for action in ("edit", "write"):
            for pattern in ("*..*", ".opencode/**", "**/.opencode/**"):
                rules.append({"action": action, "resource": pattern, "effect": "deny"})
    return rules


# ---------------------------------------------------------------- прогон


def run(
    prompt: str,
    workdir: Path,
    skills: list[Path] | None = None,
    model: str | None = None,
    agent: str = "build",
    timeout: float = 300,
    permissions: str = "read-only",
    keep_session: bool = False,
    title: str | None = None,
    prepare: bool = True,
    stop_after_skills: int | None = None,
    attach_skills: list[str] | None = None,
    stop_on_skill: str | None = None,
    stop_on_tool: list[str] | None = None,
    agents: list[Path] | None = None,
    permission_rules: list[dict] | None = None,
    transform_agent=None,
) -> dict:
    """Выполняет промпт в отдельной сессии OpenCode и возвращает результат прогона.

    `attach_skills` — id скиллов, которые нужно передать прогону явно (как
    «используй скилл X»). Без этого скилл только предлагается модели, и она
    может его не взять. Для замера срабатывания описания так делать нельзя:
    там как раз и смотрим, возьмёт ли модель скилл сама.

    `permission_rules` — явные правила прав сессии вместо именованного профиля.

    Сессии прогона — дочерние для родителя (`run_parent_id`): отдельные сессии не создаются.
    `prepare=False` — каталог уже подготовлен вызывающим (общий каталог набора).

    Возвращает: текст ответа, вызовы инструментов, сработавшие скиллы, токены, время.
    """
    if prepare:
        workdir = prepare_workdir(workdir, skills, agents, transform_agent)
    # Реестр агентов и скиллов проекта наполняется по каталогу: даём серверу
    # время увидеть скопированные файлы до создания сессии.
    time.sleep(1.5)
    model_ref = model or default_model()
    if not model_ref:
        raise OcError("Не задана модель: передай --model provider/id или запусти из сессии OpenCode.")
    provider, model_id = split_model(model_ref)
    # Дочерние агенты прогона идут на модель прогона: карточки каталога перекрывают глобальный реестр.
    write_run_agent_cards(workdir, model_ref)

    parent_id = run_parent_id(workdir)
    body: dict = {
        "location": {"directory": str(workdir)},
        "agent": agent,
        "model": {"providerID": provider, "id": model_id},
        "permissions": permission_rules if permission_rules is not None else permissions_for(permissions, workdir),
    }
    if parent_id:
        body["parentID"] = parent_id
    if title:
        body["title"] = title

    prompt_body: dict = {"text": prompt}
    if attach_skills:
        prompt_body["skills"] = [{"id": skill_id} for skill_id in attach_skills]
    fallback_text = _skill_content_prompt(prompt, attach_skills, workdir)

    started = time.time()
    result: dict = {}
    session_id = ""
    # Реестр агентов проекта наполняется не сразу: если сессию создать раньше,
    # сервер отвечает «Agent not found». Реестр каталога кэшируется, поэтому
    # повтор идёт в свежем каталоге — там реестр собирается заново.
    for attempt in range(4):
        attempt_dir = workdir if attempt == 0 or not prepare else workdir.parent / f"{workdir.name}-r{attempt}"
        if attempt and prepare:
            prepare_workdir(attempt_dir, skills, agents, transform_agent)
            write_run_agent_cards(attempt_dir, model_ref)
            body["location"]["directory"] = str(attempt_dir)
        session = api("POST", "/api/session", body)
        session = session.get("data") or session
        session_id = session["id"]
        try:
            _send_prompt(session_id, prompt_body, fallback_text)
            if _agent_missing(session_id):
                api("DELETE", f"/api/session/{session_id}")
                time.sleep(2 + attempt * 3)
                continue
            result = _collect(session_id, started, timeout, stop_on_skill, stop_on_tool, stop_after_skills)
            break
        except Exception:
            # Сессия осталась без результата: без keep_session её надо убрать, иначе она копится в каталоге.
            if not keep_session:
                try:
                    api("DELETE", f"/api/session/{session_id}")
                except OcError:
                    pass
            raise
        finally:
            if not keep_session and result:
                if result.get("stopped_early"):
                    # Прогон остановлен досрочно — гасим работающего агента.
                    try:
                        api("POST", f"/api/session/{session_id}/interrupt", {})
                    except OcError:
                        pass
                try:
                    api("DELETE", f"/api/session/{session_id}")
                except OcError:
                    pass
    empty = not result
    result["session_id"] = session_id
    result["workdir"] = str(workdir)
    result["model"] = model_ref
    if empty:
        result = {
            "ok": False,
            "error": f"агент {agent!r} не найден в реестре проекта после четырёх попыток: реестр каталога "
                     f"строится при первом обращении к нему и не перечитывается — карточки ролей и плагины "
                     f"кладите в каталог до создания сессии и берите новый путь на волну",
            "text": "",
            "full_text": "",
            "tools": [],
            "skills_used": [],
            "tokens": {},
            "duration_seconds": round(time.time() - started, 2),
        }
    return result


def session_messages(session_id: str) -> list[dict]:
    """Все сообщения сессии в порядке времени создания.

    Сервер отдаёт не больше 50 сообщений на ответ: у более длинной сессии последние сообщения
    лежат на следующей странице, а курсор нельзя сочетать с параметром `order`. Без догрузки
    страниц сессия длиннее 50 сообщений выглядит незавершённой: последнего ответа в ней не видно.
    """
    payload = api("GET", f"/api/session/{session_id}/message?order=asc")
    items: list[dict] = list(payload.get("data") or []) if isinstance(payload, dict) else list(payload or [])
    seen = {message.get("id") for message in items}
    cursor = (payload.get("cursor") or {}).get("next") if isinstance(payload, dict) else None
    for _ in range(1000):  # страниц не больше числа сообщений; защита от зацикленного курсора
        if not cursor:
            break
        page = api("GET", f"/api/session/{session_id}/message?cursor={urllib.parse.quote(str(cursor), safe='')}")
        page_items = (page.get("data") or []) if isinstance(page, dict) else (page or [])
        fresh = [message for message in page_items if message.get("id") not in seen]
        if not fresh:
            break
        items.extend(fresh)
        seen.update(message.get("id") for message in fresh)
        cursor = (page.get("cursor") or {}).get("next") if isinstance(page, dict) else None
    items.sort(key=lambda message: (message.get("time") or {}).get("created") or 0)
    return items


def _agent_missing(session_id: str, wait: float = 6.0) -> bool:
    """Сервер не нашёл агента в реестре проекта: сессию надо создать заново."""
    deadline = time.time() + wait
    while time.time() < deadline:
        for message in session_messages(session_id):
            error = message.get("error")
            # Ошибка провайдера может прийти строкой, а не объектом: тогда это не «агент не найден».
            detail = error.get("message") if isinstance(error, dict) else error
            if "Agent not found" in str(detail or ""):
                return True
        time.sleep(1.0)
    return False


def _skill_content_prompt(prompt: str, attach_skills: list[str] | None, workdir: Path) -> str | None:
    """Промпт со встроенным содержимым скиллов — запасной путь.

    Сервер ищет скилл по id в реестре проекта, а реестр нового каталога
    наполняется не мгновенно и не всегда. Тогда вместо привязки содержимое
    скилла подставляется в промпт так же, как его подставляет сам OpenCode
    при загрузке скилла.
    """
    if not attach_skills:
        return None
    blocks: list[str] = []
    for skill_id in attach_skills:
        skill_md = workdir / ".opencode" / "skills" / skill_id / "SKILL.md"
        if not skill_md.exists():
            continue
        blocks.append(f'<skill_content name="{skill_id}">\n{skill_md.read_text(encoding="utf-8")}\n</skill_content>')
    if not blocks:
        return None
    return prompt + "\n\n" + "\n\n".join(blocks)


def _send_prompt(session_id: str, prompt_body: dict, fallback_text: str | None = None, retries: int = 3) -> dict:
    """Отправляет промпт.

    Если сервер не находит скилл в реестре проекта, ждём и повторяем; если и
    после этого не находит — отправляем промпт с содержимым скилла внутри.
    """
    delay = 1.0
    for attempt in range(retries + 1):
        try:
            api("POST", f"/api/session/{session_id}/prompt", prompt_body)
            return prompt_body
        except OcError as error:
            if "Skill not found" not in str(error):
                raise
            if attempt == retries:
                if fallback_text is None:
                    raise
                body = {"text": fallback_text}
                api("POST", f"/api/session/{session_id}/prompt", body)
                return body
            time.sleep(delay)
            delay = min(delay * 2, 8.0)


def _collect(
    session_id: str,
    started: float,
    timeout: float,
    stop_on_skill: str | None = None,
    stop_on_tool: list[str] | None = None,
    stop_after_skills: int | None = None,
) -> dict:
    """Ждёт конца ответа и разбирает транскрипт.

    `stop_on_skill` — id скилла, при вызове которого ждать не нужно: для замера
    срабатывания важно, что модель взяла скилл, а не что она потом сделала.
    Если скилл не взят, ждём завершения прогона: скилл может быть открыт позже.

    `stop_on_tool` — имена инструментов, вызов которых завершает прогон досрочно.
    Ими меряют решение агента: вызвал карточку секрета или открыл форму — и всё,
    дальше ждать ответа заказчика незачем.

    По таймауту отдаём то, что успели собрать: сессия может висеть на инструменте,
    который ждёт человека (форма без ответа, карточка без заполнения). Раньше
    такие прогоны теряли доказательства целиком.
    """
    deadline = time.time() + timeout
    messages: list[dict] = []
    finished = False
    gone = False
    while time.time() < deadline:
        try:
            messages = session_messages(session_id)
        except OcError as error:
            # Сессию удалили снаружи (чистка офиса) — сохраняем то, что собрали.
            if "404" in str(error):
                gone = True
                break
            raise
        if stop_on_skill and _skill_in_messages(messages, stop_on_skill):
            result = _summarize(messages, started)
            result["stopped_early"] = True
            return result
        if stop_after_skills and _skill_calls_in_messages(messages) >= stop_after_skills:
            # Модель сделала первый выбор скиллов: дальше она только подгружает лишнее.
            result = _summarize(messages, started)
            result["stopped_early"] = True
            return result
        if stop_on_tool and _tool_in_messages(messages, stop_on_tool):
            result = _summarize(messages, started)
            result["stopped_early"] = True
            return result
        if _finished(messages):
            finished = True
            break
        time.sleep(1.0)

    result = _summarize(messages, started)
    result["stopped_early"] = False
    if not finished and not gone:
        result["error"] = result.get("error") or f"timeout {timeout:.0f}s: сессия не завершилась"
        # Доказательство есть — прогон считаем состоявшимся: ждали человека, а не сломались.
        result["ok"] = bool(result.get("text") or result.get("tools"))
    elif gone:
        result["error"] = result.get("error") or "сессия удалена снаружи"
        result["ok"] = bool(result.get("text") or result.get("tools"))
    return result


def _skill_in_messages(messages: list[dict], skill_id: str) -> bool:
    """Вызывался ли нужный скилл в уже полученной части транскрипта."""
    for message in messages:
        if message.get("type") == "assistant":
            for part in message.get("content") or []:
                if part.get("type") != "tool":
                    continue
                state = part.get("state") or {}
                entry = {"name": part.get("name") or "", "input": state.get("input") or {}}
                if _skill_of(entry) == skill_id:
                    return True
    return False


def _skill_calls_in_messages(messages: list[dict]) -> int:
    """Сколько раз модель вызывала инструмент загрузки скиллов."""
    count = 0
    for message in messages:
        if message.get("type") != "assistant":
            continue
        for part in message.get("content") or []:
            if part.get("type") == "tool" and (part.get("name") or "").lower() in ("skill", "skills"):
                count += 1
    return count


def _tool_in_messages(messages: list[dict], names: list[str]) -> bool:
    """Вызывался ли один из инструментов в уже полученной части транскрипта.

    Ждём не самого вызова, а его аргументов: пока ввод инструмента стримится,
    он пуст, и остановка на нём дала бы прогон без доказательства — что и было
    с пустыми вызовами openchamber_render в первых прогонах.
    """
    wanted = {name.lower() for name in names}
    for message in messages:
        if message.get("type") != "assistant":
            continue
        for part in message.get("content") or []:
            if part.get("type") != "tool":
                continue
            name = (part.get("name") or "").lower()
            if name not in wanted:
                continue
            state = part.get("state") or {}
            status = (state.get("status") or "").lower()
            if status not in ("completed", "error", "success"):
                continue
            return True
    return False


def _finished(messages: list[dict]) -> bool:
    """Готов ли ответ.

    Промежуточное сообщение с вызовом инструмента тоже имеет `finish`
    (`tool-calls`) — это не конец работы. Ответ закончен, когда последнее
    сообщение ассистента дошло до `stop` (или другой финальной причины).
    """
    assistant = [message for message in messages if message.get("type") == "assistant"]
    if not assistant:
        return False
    finish = assistant[-1].get("finish")
    return bool(finish) and finish != "tool-calls"


def _summarize(messages: list[dict], started: float) -> dict:
    texts: list[str] = []
    tools: list[dict] = []
    skills_used: list[str] = []
    tokens: dict = {}
    error = None

    for message in messages:
        kind = message.get("type")
        if kind == "assistant":
            tokens = message.get("tokens") or tokens
            if message.get("error"):
                error = message["error"]
            for part in message.get("content") or []:
                part_type = part.get("type")
                if part_type == "text":
                    texts.append(part.get("text") or "")
                elif part_type == "tool":
                    state = part.get("state") or {}
                    error = state.get("error")
                    entry = {
                        "name": part.get("name") or "",
                        "status": state.get("status") or "",
                        "input": state.get("input") or {},
                        "error": error if isinstance(error, str) else str(error or ""),
                    }
                    tools.append(entry)
                    skill = _skill_of(entry)
                    if skill and skill not in skills_used:
                        skills_used.append(skill)
        elif kind == "skill":
            name = message.get("skill") or message.get("name")
            if name and name not in skills_used:
                skills_used.append(name)
        elif kind == "user":
            # Скилл, переданный прогону явно, приезжает вложением в сообщение.
            for attached in message.get("skills") or []:
                name = attached.get("id") or attached.get("name") if isinstance(attached, dict) else attached
                if name and name not in skills_used:
                    skills_used.append(name)
            # Запасной путь: скилл встроен в текст промпта.
            for skill_id in re.findall(r'<skill_content name="([^"]+)"', str(message.get("text") or "")):
                if skill_id not in skills_used:
                    skills_used.append(skill_id)

    filled = [part for part in texts if part.strip()]
    return {
        "ok": error is None,
        "error": error,
        # Ответ — последний содержательный текст; более ранние реплики («подожду,
        # пока подгрузится навык») уходят в полный текст.
        "text": filled[-1].strip() if filled else "",
        "full_text": "\n".join(filled).strip(),
        "tools": tools,
        "skills_used": skills_used,
        "tokens": tokens,
        "duration_seconds": round(time.time() - started, 2),
    }


def _skill_of(entry: dict) -> str | None:
    """Имя скилла, если вызов инструмента был обращением к скиллу."""
    name = (entry.get("name") or "").lower()
    if name not in ("skill", "skills"):
        return None
    payload = entry.get("input") or {}
    for key in ("id", "skill", "name"):
        value = payload.get(key)
        if isinstance(value, str) and value:
            return value
    return ""


def triggered(result: dict, skill_name: str) -> bool:
    """Сработал ли в прогоне нужный скилл."""
    return skill_name in (result.get("skills_used") or [])


# ---------------------------------------------------------------- самопроверка


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Проверка связи с сервером OpenCode")
    parser.add_argument("--prompt", default="Ответь одним словом: работает?")
    parser.add_argument("--workdir", default="/tmp/skill-creator-check")
    parser.add_argument("--model", default=None)
    parser.add_argument("--agent", default="build")
    args = parser.parse_args()

    print("сервер:", server_url())
    print("пароль:", "найден" if server_password() else "не найден")
    print("модель по умолчанию:", default_model() or "не определена")
    try:
        result = run(
            args.prompt,
            Path(args.workdir),
            model=args.model,
            agent=args.agent,
            timeout=120,
            permissions="read-only",
        )
    except OcError as error:
        print("ошибка:", error)
        return 1
    print("текст:", result["text"][:300])
    print("токены:", result["tokens"])
    print("время, с:", result["duration_seconds"])
    print("скиллы:", result["skills_used"])
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
