#!/usr/bin/env python3
"""Управление исследовательской лабораторией: одна Debian VM на исследование.

Создаёт машину через клиент облака `infra-cloudcore`, ставит инструментарий,
проверяет готовность и выполняет команды и передачу файлов по SSH. Удаления и
пересоздания машин здесь нет: лаборатория сохраняется до отдельного поручения.

Правила безопасности:
- запись о машине сохраняется до ожидания SSH, поэтому повторный вызов не создаёт дубль;
- при занятом имени машина принимается только с меткой `research-id` на самой машине;
- при недоступном облаке, повреждённом состоянии и параллельном запуске создание не выполняется;
- остановка отклоняется, если состояние очереди заданий неизвестно;
- чужая группа безопасности требует явного разрешения с причиной.

Состояние лабораторий: `~/.config/re-lab/labs.json` (без секретов). Секреты облака
читает клиент облака из переменных окружения `OS_*`; здесь они не обрабатываются.

Использование:
    python3 scripts/lab.py provision --research-id <id> --prefix <префикс> --flavor <флейвор> \
        --image <образ> --network <сеть> --keypair <пара> --secgroup <группа> --ssh-user <пользователь> --ssh-key <путь> \
        [--allow-foreign-secgroup --secgroup-reason <причина>]
    python3 scripts/lab.py status --research-id <id>
    python3 scripts/lab.py install --research-id <id>
    python3 scripts/lab.py selfcheck --research-id <id>
    python3 scripts/lab.py run --research-id <id> [--as-user <пользователь>] -- <команда>
    python3 scripts/lab.py upload --research-id <id> <локальный> <удалённый>
    python3 scripts/lab.py download --research-id <id> <удалённый> <локальный>
    python3 scripts/lab.py start --research-id <id>
    python3 scripts/lab.py stop --research-id <id> --project-dir <каталог исследования> | --no-queue
    python3 scripts/lab.py mcp-config --research-id <id>

Код возврата: 0 — успех; 1 — ошибка; 2 — неверные аргументы или отказ по правилам; 4 — машина не готова.
"""
from __future__ import annotations

import argparse
import fcntl
import ipaddress
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
from pathlib import Path

CLOUD_CLIENT = Path(__file__).resolve().parents[3] / "infra" / "infra-cloudcore" / "scripts" / "cc.py"
INSTALLER = Path(__file__).resolve().parent / "install-lab.sh"
STATE = Path(os.environ.get("RE_LAB_STATE", "~/.config/re-lab/labs.json")).expanduser()
LOCK = STATE.with_suffix(".lock")
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,40}$")
SSH_OPTIONS = ["-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new", "-o", "ConnectTimeout=15",
               "-o", "ServerAliveInterval=30"]
LAB_DIR = "/opt/manage-re-lab"
RESEARCH_ROOT = LAB_DIR + "/research"
CHECKPOINT_DIR = RESEARCH_ROOT + "/checkpoints/ghidra"
MARKER = LAB_DIR + "/research-id"
RESEARCH_USER = "researcher"
STARTUP_TIMEOUT_MS = 1800000


def fail(message: str, code: int = 1) -> int:
    print(message, file=sys.stderr)
    return code


def load_state() -> dict:
    if not STATE.is_file():
        return {}
    try:
        data = json.loads(STATE.read_text(encoding="utf-8"))
    except ValueError as error:
        raise SystemExit(f"состояние лабораторий повреждено ({STATE}): {error}; создание и изменение запрещены")
    if not isinstance(data, dict):
        raise SystemExit(f"состояние лабораторий повреждено ({STATE}): ожидается объект")
    return data


def save_state(state: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=STATE.parent, prefix=".labs-", suffix=".tmp")
    with os.fdopen(handle, "w", encoding="utf-8") as stream:
        json.dump(state, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, STATE)


def record(state: dict, research_id: str) -> dict:
    item = state.get(research_id)
    if not item:
        raise SystemExit(f"лаборатория {research_id} не зарегистрирована: {STATE}")
    return item


def cloud(*arguments: str, timeout: float = 900.0) -> tuple[int, object]:
    process = subprocess.run([sys.executable, str(CLOUD_CLIENT), "--json", *arguments],
                             capture_output=True, text=True, timeout=timeout)
    text = process.stdout.strip()
    try:
        payload = json.loads(text) if text else None
    except ValueError:
        payload = {"raw": text[-2000:]}
    if process.returncode != 0:
        payload = {"error": process.stderr.strip()[-800:] or payload}
    return process.returncode, payload


def ipv4_list(value: object) -> list[str]:
    """Адреса из ответа облака: строка или список, только корректные IPv4."""
    items = [value] if isinstance(value, str) else list(value) if isinstance(value, list) else []
    result = []
    for item in items:
        try:
            if ipaddress.ip_address(str(item)).version == 4:
                result.append(str(item))
        except ValueError:
            continue
    return result


def journal_path() -> Path:
    return STATE.with_name("created.json")


def journal_add(server_id: str) -> None:
    path = journal_path()
    try:
        ids = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []
    except (OSError, ValueError):
        ids = []
    if server_id not in ids:
        ids.append(server_id)
    path.write_text(json.dumps(ids, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def journal_has(server_id: str) -> bool:
    path = journal_path()
    try:
        return server_id in json.loads(path.read_text(encoding="utf-8")) if path.is_file() else False
    except (OSError, ValueError):
        return False


def servers_of(prefix: str) -> list[dict]:
    code, payload = cloud("inspect", "--prefix", prefix)
    if code != 0:
        raise SystemExit("облако недоступно: список машин не прочитан")
    items = payload.get("servers") if isinstance(payload, dict) else payload
    return [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []


def ssh_base(lab: dict) -> list[str]:
    return ["ssh", "-i", lab["ssh_key"], *SSH_OPTIONS, f"{lab['ssh_user']}@{lab['ip']}"]


def elevate(lab: dict) -> str:
    return "" if lab["ssh_user"] == "root" else "sudo -n "


def ssh(lab: dict, command: str, timeout: float = 3600.0) -> subprocess.CompletedProcess:
    # ssh собирает аргументы в одну строку: команда для удалённой оболочки должна быть заключена в кавычки.
    return subprocess.run([*ssh_base(lab), "bash", "-c", shlex.quote(command)], capture_output=True, text=True, timeout=timeout)


def wait_ssh(lab: dict, attempts: int = 30, pause: float = 10.0) -> bool:
    for _ in range(attempts):
        try:
            if ssh(lab, "true", timeout=40).returncode == 0:
                return True
        except (OSError, subprocess.TimeoutExpired):
            pass
        time.sleep(pause)
    return False


def marker_matches(lab: dict, research_id: str) -> bool:
    probe = ssh(lab, f"cat {MARKER} 2>/dev/null", timeout=60)
    return probe.returncode == 0 and probe.stdout.strip() == research_id


def user_data(research_id: str) -> str:
    # В одинарных кавычках YAML перевод строки не разворачивается: пишем идентификатор без перевода строки.
    return "#cloud-config\nwrite_files:\n  - path: " + MARKER + "\n    content: \"" + research_id + "\"\n    permissions: '0644'\n"


def provision(args: argparse.Namespace) -> int:
    if not ID_RE.match(args.research_id):
        return fail("research-id: строчные латинские буквы, цифры и дефис, до 41 символа", 2)
    if not args.secgroup.startswith(args.prefix) and not args.allow_foreign_secgroup:
        return fail(f"группа безопасности {args.secgroup} не принадлежит префиксу {args.prefix}: "
                    "передайте --allow-foreign-secgroup и --secgroup-reason", 2)
    if args.allow_foreign_secgroup and not args.secgroup_reason:
        return fail("для чужой группы безопасности нужна причина: --secgroup-reason", 2)
    STATE.parent.mkdir(parents=True, exist_ok=True)
    with open(LOCK, "a+", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            return provision_locked(args)
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def provision_locked(args: argparse.Namespace) -> int:
    state = load_state()
    if args.research_id in state:
        return reconcile(args, state)
    code, _ = cloud("auth")
    if code != 0:
        return fail("облако недоступно: создание не выполняется")
    name = f"{args.prefix}-{args.research_id}"
    existing = next((item for item in servers_of(args.prefix) if item.get("name") == name and item.get("status") != "DELETED"), None)
    created = False
    if existing is None:
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False, encoding="utf-8") as data:
            data.write(user_data(args.research_id))
        try:
            code, payload = cloud("create", "--name", name, "--flavor", args.flavor, "--image", args.image,
                                  "--network", args.network, "--keypair", args.keypair, "--secgroup", args.secgroup,
                                  "--prefix", args.prefix, "--wait", str(args.wait), "--user-data", data.name)
        finally:
            os.unlink(data.name)
        created = code == 0
        server_id = payload.get("id") if isinstance(payload, dict) else None
        addresses = ipv4_list(payload.get("ipv4")) if isinstance(payload, dict) else []
        if created and server_id:
            journal_add(server_id)
    else:
        server_id, addresses = existing.get("id"), ipv4_list(existing.get("ipv4"))
    # Неопределённый исход создания: сверяем имя и UUID по фактическому списку машин.
    if not server_id or not addresses:
        found = next((item for item in servers_of(args.prefix) if item.get("name") == name and item.get("status") != "DELETED"), None)
        if not found or not found.get("id") or not ipv4_list(found.get("ipv4")):
            return fail(f"машина {name} не создана и не найдена: код {code}, {json.dumps(payload, ensure_ascii=False)[:400] if existing is None else 'имя занято'}")
        server_id, addresses = found["id"], ipv4_list(found.get("ipv4"))
    lab = {"research_id": args.research_id, "name": name, "prefix": args.prefix, "server_id": server_id, "ip": addresses[0],
           "flavor": args.flavor, "image": args.image, "network": args.network, "keypair": args.keypair,
           "secgroup": args.secgroup, "ssh_user": args.ssh_user, "ssh_key": str(Path(args.ssh_key).expanduser()),
           "research_root": RESEARCH_ROOT, "checkpoint_dir": CHECKPOINT_DIR, "research_user": RESEARCH_USER,
           "created": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "ssh": "pending"}
    if args.allow_foreign_secgroup:
        lab["secgroup_foreign_reason"] = args.secgroup_reason
    # UUID сохраняется до ожидания SSH: повторный вызов не создаёт дубль.
    state[args.research_id] = lab
    save_state(state)
    if not wait_ssh(lab):
        return fail(f"машина {name} создана ({server_id}), но SSH не ответил; запись сохранена", 4)
    if not created and not journal_has(server_id) and not marker_matches(lab, args.research_id):
        state.pop(args.research_id, None)
        save_state(state)
        return fail(f"машина {name} уже существовала и не помечена как {args.research_id}: чужой стенд не присоединяется", 2)
    lab["ssh"] = "ok"
    lab["owned"] = True
    state[args.research_id] = lab
    save_state(state)
    print(json.dumps({"lab": lab, "ssh": "ok", "adopted": not created}, ensure_ascii=False, indent=2))
    return 0


def reconcile(args: argparse.Namespace, state: dict) -> int:
    """Сверка существующей записи с облаком: адрес и доступ по SSH, без создания дубля."""
    lab = state[args.research_id]
    code, payload = cloud("inspect", "--prefix", lab["prefix"])
    items = payload.get("servers") if isinstance(payload, dict) else payload
    server = next((item for item in items if isinstance(item, dict) and item.get("id") == lab["server_id"]), None) if isinstance(items, list) else None
    if code != 0 or server is None:
        print(json.dumps({"lab": lab, "note": "запись не сверена: облако недоступно или машина не найдена; дубль не создаётся"},
                         ensure_ascii=False, indent=2))
        return 0
    if server.get("name") != lab["name"]:
        return fail(f"машина {lab['server_id']} называется {server.get('name')}, а не {lab['name']}: запись не обновляется", 2)
    addresses = ipv4_list(server.get("ipv4"))
    if addresses and addresses[0] != lab["ip"]:
        lab["ip"] = addresses[0]
    if lab.get("ssh") != "ok":
        if not wait_ssh(lab, attempts=6):
            state[args.research_id] = lab
            save_state(state)
            return fail(f"машина {lab['name']} найдена, но SSH не ответил; адрес обновлён", 4)
        lab["ssh"] = "ok"
    if not lab.get("owned"):
        if not journal_has(lab["server_id"]) and not marker_matches(lab, args.research_id):
            return fail(f"машина {lab['name']} не помечена как {args.research_id}: принадлежность не подтверждена", 2)
        lab["owned"] = True
    state[args.research_id] = lab
    save_state(state)
    print(json.dumps({"lab": lab, "note": "запись сверена с облаком, дубль не создаётся"}, ensure_ascii=False, indent=2))
    return 0


def status(args: argparse.Namespace) -> int:
    lab = record(load_state(), args.research_id)
    code, payload = cloud("inspect", "--prefix", lab["prefix"])
    items = payload.get("servers") if isinstance(payload, dict) else payload
    server = None
    if isinstance(items, list):
        server = next((item for item in items if isinstance(item, dict) and item.get("id") == lab["server_id"]), None)
    if server:
        cloud_status = server.get("status", "неизвестно")
    else:
        cloud_status = "не найдена в списке" if code == 0 else "облако недоступно"
    result = {"lab": lab, "cloud_status": cloud_status}
    probe = ssh(lab, "uname -sr; df -h --output=avail,pcent " + RESEARCH_ROOT + " 2>/dev/null | tail -1; free -g | sed -n 2p", timeout=60)
    result["ssh_ready"] = probe.returncode == 0
    if result["ssh_ready"]:
        result["probe"] = probe.stdout.strip()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ssh_ready"] else 4


def install(args: argparse.Namespace) -> int:
    lab = record(load_state(), args.research_id)
    if not wait_ssh(lab, attempts=6):
        return fail("SSH недоступен: проверьте пользователя и ключ", 4)
    with INSTALLER.open("rb") as stream:
        process = subprocess.run([*ssh_base(lab), elevate(lab) + "bash -s install"], stdin=stream,
                                 capture_output=True, text=True, timeout=7200)
    print(process.stdout[-6000:])
    if process.returncode != 0:
        return fail(f"установка завершилась с кодом {process.returncode}: {process.stderr.strip()[-1500:]}")
    return 0


def selfcheck(args: argparse.Namespace) -> int:
    lab = record(load_state(), args.research_id)
    with INSTALLER.open("rb") as stream:
        process = subprocess.run([*ssh_base(lab), elevate(lab) + "bash -s check"], stdin=stream, capture_output=True, text=True, timeout=900)
    print(process.stdout[-6000:])
    if process.returncode != 0:
        return fail(f"самопроверка не прошла: {process.stderr.strip()[-800:]}", 4)
    return 0


def run(args: argparse.Namespace) -> int:
    lab = record(load_state(), args.research_id)
    command = " ".join(args.command)
    if not command:
        return fail("команда не указана", 2)
    user = args.as_user or lab.get("research_user", RESEARCH_USER)
    prefix = "" if user == lab["ssh_user"] else f"{elevate(lab)}runuser -u {shlex.quote(user)} -- "
    process = ssh(lab, f"{prefix}bash -c {shlex.quote(command)}")
    sys.stdout.write(process.stdout)
    sys.stderr.write(process.stderr)
    return process.returncode


def transfer(args: argparse.Namespace, direction: str) -> int:
    lab = record(load_state(), args.research_id)
    remote = f"{lab['ssh_user']}@{lab['ip']}:{args.remote}"
    if direction == "upload":
        source, target = args.local, remote
    else:
        source, target = remote, args.local
    process = subprocess.run(["scp", "-r", "-i", lab["ssh_key"], *SSH_OPTIONS, source, target], capture_output=True, text=True, timeout=7200)
    if process.returncode != 0:
        return fail(f"передача не выполнена: {process.stderr.strip()[-600:]}")
    print(json.dumps({"ok": True, "direction": direction, "source": source, "target": target}, ensure_ascii=False))
    return 0


def queue_state(project_dir: str | None) -> tuple[str, int]:
    """Состояние очереди: 'нет', 'ok' или 'неизвестно'; второе значение — активные задачи."""
    if not project_dir:
        return "нет", 0
    queue = Path(project_dir) / "queue.json"
    if not queue.is_file():
        return "нет", 0
    try:
        tasks = json.loads(queue.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "неизвестно", 0
    if not isinstance(tasks, list):
        return "неизвестно", 0
    return "ok", sum(1 for task in tasks if isinstance(task, dict) and task.get("state") == "running")


def power(args: argparse.Namespace, action: str) -> int:
    state = load_state()
    lab = record(state, args.research_id)
    if action == "off":
        if not args.project_dir and not args.no_queue:
            return fail("остановка отклонена: состояние очереди неизвестно; передайте --project-dir или --no-queue", 2)
        kind, running = queue_state(args.project_dir)
        if kind == "неизвестно":
            return fail("остановка отклонена: очередь заданий не читается", 2)
        if running:
            return fail(f"остановка отклонена: активных задач в очереди — {running}", 2)
    code, payload = cloud("power", "--id", lab["server_id"], action)
    if code != 0:
        return fail(f"операция питания не выполнена: {json.dumps(payload, ensure_ascii=False)[:500]}")
    lab["last_power"] = {"action": action, "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    save_state(state)
    print(json.dumps({"lab": lab, "power": action}, ensure_ascii=False, indent=2))
    return 0


def mcp_config(args: argparse.Namespace) -> int:
    lab = record(load_state(), args.research_id)
    # Команда без оболочки: ssh собирает аргументы в одну строку, кавычки в ней не сохраняются.
    # Анализ выполняется от непривилегированного пользователя.
    server = {"type": "local", "codemode": False,
              "command": ["ssh", "-i", lab["ssh_key"], *SSH_OPTIONS, "-T", f"{lab['ssh_user']}@{lab['ip']}",
                          elevate(lab) + f"runuser -u {lab.get('research_user', RESEARCH_USER)} --",
                          "env", f"REA_GHIDRA_CHECKPOINT_DIR={lab['checkpoint_dir']}",
                          f"REA_GHIDRA_STARTUP_TIMEOUT_MS={STARTUP_TIMEOUT_MS}", "/usr/local/bin/rea", "mcp"]}
    print(json.dumps({"mcp": {"servers": {f"rea-{args.research_id}": server}}}, ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="action", required=True)
    sub = commands.add_parser("provision")
    sub.add_argument("--research-id", required=True)
    sub.add_argument("--prefix", required=True)
    sub.add_argument("--flavor", required=True)
    sub.add_argument("--image", required=True)
    sub.add_argument("--network", required=True)
    sub.add_argument("--keypair", required=True)
    sub.add_argument("--secgroup", required=True)
    sub.add_argument("--ssh-user", required=True)
    sub.add_argument("--ssh-key", required=True)
    sub.add_argument("--wait", type=float, default=600.0)
    sub.add_argument("--allow-foreign-secgroup", action="store_true")
    sub.add_argument("--secgroup-reason")
    for name in ("status", "install", "selfcheck", "mcp-config"):
        sub = commands.add_parser(name)
        sub.add_argument("--research-id", required=True)
    sub = commands.add_parser("run")
    sub.add_argument("--research-id", required=True)
    sub.add_argument("--as-user")
    sub.add_argument("command", nargs=argparse.REMAINDER)
    for name in ("start", "stop"):
        sub = commands.add_parser(name)
        sub.add_argument("--research-id", required=True)
        sub.add_argument("--project-dir")
        sub.add_argument("--no-queue", action="store_true")
    sub = commands.add_parser("upload")
    sub.add_argument("--research-id", required=True)
    sub.add_argument("local")
    sub.add_argument("remote")
    sub = commands.add_parser("download")
    sub.add_argument("--research-id", required=True)
    sub.add_argument("remote")
    sub.add_argument("local")
    args = parser.parse_args()
    if args.action == "run" and args.command and args.command[0] == "--":
        args.command = args.command[1:]
    handlers = {"provision": provision, "status": status, "install": install, "selfcheck": selfcheck, "run": run,
                "upload": lambda a: transfer(a, "upload"), "download": lambda a: transfer(a, "download"),
                "start": lambda a: power(a, "on"), "stop": lambda a: power(a, "off"), "mcp-config": mcp_config}
    return handlers[args.action](args)


if __name__ == "__main__":
    raise SystemExit(main())
