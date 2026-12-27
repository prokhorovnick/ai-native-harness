#!/usr/bin/env python3
"""Управление исследовательской лабораторией: одна Debian VM на исследование.

Создаёт машину через клиент облака `infra-cloudcore`, ставит инструментарий,
проверяет готовность и выполняет команды и передачу файлов по SSH. Удаления и
пересоздания машин здесь нет: лаборатория сохраняется до отдельного поручения.

Состояние лабораторий: `~/.config/re-lab/labs.json` (без секретов). Секреты облака
читает клиент облака из переменных окружения `OS_*`; здесь они не обрабатываются.

Использование:
    python3 scripts/lab.py provision --research-id <id> --prefix <префикс> --flavor <флейвор> \
        --image <образ> --network <сеть> --keypair <пара> --secgroup <группа> --ssh-user <пользователь> --ssh-key <путь>
    python3 scripts/lab.py status --research-id <id>
    python3 scripts/lab.py install --research-id <id>
    python3 scripts/lab.py selfcheck --research-id <id>
    python3 scripts/lab.py run --research-id <id> -- <команда>
    python3 scripts/lab.py upload --research-id <id> <локальный> <удалённый>
    python3 scripts/lab.py download --research-id <id> <удалённый> <локальный>
    python3 scripts/lab.py start --research-id <id> [--project-dir <каталог исследования>]
    python3 scripts/lab.py stop --research-id <id> [--project-dir <каталог исследования>]
    python3 scripts/lab.py mcp-config --research-id <id>

Код возврата: 0 — успех; 1 — ошибка; 2 — неверные аргументы; 4 — машина не готова.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

CLOUD_CLIENT = Path(__file__).resolve().parents[3] / "infra" / "infra-cloudcore" / "scripts" / "cc.py"
INSTALLER = Path(__file__).resolve().parent / "install-lab.sh"
STATE = Path(os.environ.get("RE_LAB_STATE", "~/.config/re-lab/labs.json")).expanduser()
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,40}$")
SSH_OPTIONS = ["-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new", "-o", "ConnectTimeout=15",
               "-o", "ServerAliveInterval=30"]
RESEARCH_ROOT = "/opt/manage-re-lab/research"
CHECKPOINT_DIR = RESEARCH_ROOT + "/checkpoints/ghidra"


def fail(message: str, code: int = 1) -> int:
    print(message, file=sys.stderr)
    return code


def load_state() -> dict:
    if not STATE.is_file():
        return {}
    try:
        data = json.loads(STATE.read_text(encoding="utf-8"))
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def save_state(state: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    temporary = STATE.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(STATE)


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


def ssh_base(lab: dict) -> list[str]:
    return ["ssh", "-i", lab["ssh_key"], *SSH_OPTIONS, f"{lab['ssh_user']}@{lab['ip']}"]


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


def provision(args: argparse.Namespace) -> int:
    if not ID_RE.match(args.research_id):
        return fail("research-id: строчные латинские буквы, цифры и дефис, до 41 символа", 2)
    state = load_state()
    if args.research_id in state:
        print(json.dumps({"lab": state[args.research_id], "note": "лаборатория уже зарегистрирована, дубль не создаётся"},
                         ensure_ascii=False, indent=2))
        return 0
    name = f"{args.prefix}-{args.research_id}"
    code, payload = cloud("create", "--name", name, "--flavor", args.flavor, "--image", args.image,
                          "--network", args.network, "--keypair", args.keypair, "--secgroup", args.secgroup,
                          "--prefix", args.prefix, "--wait", str(args.wait))
    server_id = payload.get("id") if isinstance(payload, dict) else None
    addresses = payload.get("ipv4") if isinstance(payload, dict) else None
    if not server_id:
        for item in servers_of(args.prefix):
            if item.get("name") == name:
                server_id, addresses = item.get("id"), item.get("ipv4")
    if not server_id or not addresses:
        return fail(f"машина {name} не создана: код {code}, {json.dumps(payload, ensure_ascii=False)[:600]}")
    lab = {"research_id": args.research_id, "name": name, "prefix": args.prefix, "server_id": server_id, "ip": addresses[0],
           "flavor": args.flavor, "image": args.image, "network": args.network, "keypair": args.keypair,
           "secgroup": args.secgroup, "ssh_user": args.ssh_user, "ssh_key": str(Path(args.ssh_key).expanduser()),
           "research_root": RESEARCH_ROOT, "checkpoint_dir": CHECKPOINT_DIR,
           "created": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    if not wait_ssh(lab):
        state[args.research_id] = lab
        save_state(state)
        return fail(f"машина {name} создана ({server_id}), но SSH не ответил; запись сохранена", 4)
    state[args.research_id] = lab
    save_state(state)
    print(json.dumps({"lab": lab, "ssh": "ok"}, ensure_ascii=False, indent=2))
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
        elevate = "" if lab["ssh_user"] == "root" else "sudo -n "
        process = subprocess.run([*ssh_base(lab), elevate + "bash -s install"], stdin=stream,
                                 capture_output=True, text=True, timeout=7200)
    print(process.stdout[-6000:])
    if process.returncode != 0:
        return fail(f"установка завершилась с кодом {process.returncode}: {process.stderr.strip()[-1500:]}")
    return 0


def selfcheck(args: argparse.Namespace) -> int:
    lab = record(load_state(), args.research_id)
    with INSTALLER.open("rb") as stream:
        process = subprocess.run([*ssh_base(lab), "bash -s check"], stdin=stream, capture_output=True, text=True, timeout=600)
    print(process.stdout[-6000:])
    if process.returncode != 0:
        return fail(f"самопроверка не прошла: {process.stderr.strip()[-800:]}", 4)
    return 0


def run(args: argparse.Namespace) -> int:
    lab = record(load_state(), args.research_id)
    command = " ".join(args.command)
    if not command:
        return fail("команда не указана", 2)
    process = ssh(lab, command)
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


def active_tasks(project_dir: str | None) -> int:
    if not project_dir:
        return 0
    queue = Path(project_dir) / "queue.json"
    if not queue.is_file():
        return 0
    try:
        tasks = json.loads(queue.read_text(encoding="utf-8"))
    except ValueError:
        return 0
    return sum(1 for task in tasks if isinstance(task, dict) and task.get("state") == "running")


def power(args: argparse.Namespace, action: str) -> int:
    state = load_state()
    lab = record(state, args.research_id)
    if action == "off":
        running = active_tasks(args.project_dir)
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
    server = {"type": "local", "codemode": False,
              "command": ["ssh", "-i", lab["ssh_key"], *SSH_OPTIONS, "-T", f"{lab['ssh_user']}@{lab['ip']}",
                          "env", f"REA_GHIDRA_CHECKPOINT_DIR={lab['checkpoint_dir']}",
                          f"REA_GHIDRA_STARTUP_TIMEOUT_MS={lab.get('rea_startup_timeout_ms', 1800000)}",
                          "/usr/local/bin/rea", "mcp"]}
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
    for name in ("status", "install", "selfcheck", "mcp-config"):
        sub = commands.add_parser(name)
        sub.add_argument("--research-id", required=True)
    sub = commands.add_parser("run")
    sub.add_argument("--research-id", required=True)
    sub.add_argument("command", nargs=argparse.REMAINDER)
    for name in ("start", "stop"):
        sub = commands.add_parser(name)
        sub.add_argument("--research-id", required=True)
        sub.add_argument("--project-dir")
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
