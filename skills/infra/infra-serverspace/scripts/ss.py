#!/usr/bin/env python3
"""Serverspace (Public API v1): жизненный цикл виртуальных машин.

Проверка проекта, локации, образы, цена, создание сервера с ожиданием задачи,
питание, изменение, удаление. Ключ API — в переменной окружения (имя задаёт
`--token-env`) или в файле `--token-file` (0600). Значение ключа и поле
`password` из ответов не печатаются.

Ограничения:
- создание и удаление требуют `--prefix`: имя сервера должно начинаться с префикса продукта;
- создание не создаёт дубль: сервер с таким именем уже есть — выход с кодом 3;
- цена выше `--max-price` (по умолчанию 900) — отказ, пока не передан `--allow-expensive`;
- удаление требует `--confirm`;
- `--dry-run` печатает запросы и ничего не отправляет.

Коды возврата: 0 — успех; 1 — ошибка API; 2 — нарушены ограничения или валидация;
3 — сервер уже существует; 4 — ожидание истекло.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

EXIT_OK, EXIT_API, EXIT_GUARD, EXIT_EXISTS, EXIT_TIMEOUT = 0, 1, 2, 3, 4
BASES = {"ru": "https://api.serverspace.ru", "io": "https://api.serverspace.io"}
TASK_DONE = {"Completed": "ok", "Failed": "fail", "Canceled": "fail"}
SENSITIVE_FIELDS = ("password", "token", "api_key")


class ApiError(RuntimeError):
    def __init__(self, method: str, url: str, status: int, body: str):
        super().__init__(f"{method} {url} → HTTP {status}: {body[:400]}")
        self.status = status


class GuardError(RuntimeError):
    pass


def http(method: str, url: str, token: str | None = None, body: dict | None = None, timeout: float = 60.0):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method=method)
    request.add_header("Content-Type", "application/json")
    if token:
        request.add_header("X-API-KEY", token)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
            return (json.loads(raw) if raw else {}), {}
    except urllib.error.HTTPError as error:
        raise ApiError(method, url, error.code, error.read().decode(errors="replace")) from error
    except urllib.error.URLError as error:
        raise ApiError(method, url, 0, f"сеть недоступна: {error.reason}") from error


def strip_secrets(value):
    if isinstance(value, dict):
        return {key: strip_secrets(item) for key, item in value.items() if key not in SENSITIVE_FIELDS}
    if isinstance(value, list):
        return [strip_secrets(item) for item in value]
    return value


class Client:
    def __init__(self, base: str, token: str | None, dry_run: bool = False, transport=None):
        self.base = base.rstrip("/")
        self.token = token
        self.dry_run = dry_run
        self.transport = transport or http

    def call(self, method: str, path: str, body: dict | None = None):
        url = f"{self.base}/api/v1{path}"
        if self.dry_run:
            print(f"DRY-RUN {method} {url}" + (f" body={json.dumps(body, ensure_ascii=False)}" if body is not None else ""))
            return {"dry_run": True}
        if not self.token:
            raise GuardError("нет ключа API: передай его через переменную окружения или --token-file")
        payload, _ = self.transport(method, url, self.token, body)
        return strip_secrets(payload)

    def project(self) -> dict:
        return self.call("GET", "/project")

    def servers(self) -> list[dict]:
        return self.call("GET", "/servers").get("servers", [])

    def server(self, server_id: str) -> dict:
        payload = self.call("GET", f"/servers/{server_id}")
        return payload.get("server", payload) if isinstance(payload, dict) else payload

    def locations(self) -> list[dict]:
        return self.call("GET", "/locations").get("locations", [])

    def images(self) -> list[dict]:
        return self.call("GET", "/images").get("images", [])

    def price(self, body: dict) -> float:
        return float(self.call("POST", "/servers/price", body).get("price", 0))

    def task(self, task_id: str) -> dict:
        payload = self.call("GET", f"/tasks/{task_id}")
        return payload.get("task", payload) if isinstance(payload, dict) else payload

    def wait_task(self, task_id: str, timeout: float, interval: float = 5.0) -> dict:
        deadline = time.time() + timeout
        last: dict = {}
        while time.time() < deadline:
            last = self.task(task_id)
            status = last.get("is_completed")
            if status in TASK_DONE:
                return last
            time.sleep(interval)
        raise TimeoutError(f"задача {task_id} не завершилась за {timeout:.0f} с; последний статус {last.get('is_completed')}")


def check_prefix(name: str, prefix: str | None, action: str) -> None:
    if not prefix:
        raise GuardError(f"для действия «{action}» нужен --prefix: граница продукта")
    if not name.startswith(prefix):
        raise GuardError(f"имя «{name}» не начинается с префикса «{prefix}»: действие «{action}» отклонено")


def validate_create(location: dict, cpu: int, ram_mb: int, disk_mb: int, bandwidth: int) -> None:
    if not location.get("allow_creating_servers"):
        raise GuardError(f"в локации {location.get('id')} создание серверов запрещено")
    if cpu not in (location.get("cpu_quantity_options") or [cpu]):
        raise GuardError(f"cpu={cpu} не входит в опции локации {location.get('id')}")
    if ram_mb not in (location.get("ram_size_options") or [ram_mb]):
        raise GuardError(f"ram_mb={ram_mb} не входит в опции локации {location.get('id')}")
    # Шаг диска проверяет API: при 400 исправить размер по телу ошибки.
    minimum = int(location.get("system_volume_min") or 0)
    if disk_mb < minimum:
        raise GuardError(f"диск {disk_mb} МБ меньше минимума локации {minimum} МБ")
    if bandwidth % 10:
        raise GuardError(f"канал {bandwidth} Мбит/с не кратен 10")
    low = int(location.get("bandwidth_min") or 0)
    high = int(location.get("bandwidth_max") or 10 ** 9)
    if not low <= bandwidth <= high:
        raise GuardError(f"канал {bandwidth} Мбит/с вне границ локации {low}–{high}")


def create_body(name: str, location_id: str, image_id: str, cpu: int, ram_mb: int, disk_mb: int,
                bandwidth: int, ssh_key_ids: list[int], tags: list[str]) -> dict:
    return {
        "name": name,
        "location_id": location_id,
        "image_id": image_id,
        "cpu": cpu,
        "ram_mb": ram_mb,
        "volumes": [{"name": "boot", "size_mb": disk_mb}],
        "networks": [{"bandwidth_mbps": bandwidth}],
        "applications": [],
        "tags": tags,
        "backup": None,
        "ssh_key_ids": ssh_key_ids,
    }


def server_ipv4(server: dict) -> str:
    addresses = [nic.get("ip_address") for nic in server.get("nics", []) if nic.get("ip_address")]
    addresses += server.get("ip_addresses") or []
    return ",".join(dict.fromkeys(address for address in addresses if address and ":" not in address))


def server_summary(server: dict) -> dict:
    return {"id": server.get("id"), "name": server.get("name"), "state": server.get("state"),
            "location": server.get("location_id"), "ipv4": server_ipv4(server)}


def emit(data, as_json: bool) -> None:
    if as_json:
        print(json.dumps(strip_secrets(data), ensure_ascii=False, indent=2))
    elif isinstance(data, list):
        for item in data:
            print(" ".join(f"{key}={value}" for key, value in strip_secrets(item).items()))
    elif isinstance(data, dict):
        for key, value in strip_secrets(data).items():
            print(f"{key}={value}")
    else:
        print(data)


def resolve_token(args: argparse.Namespace) -> str | None:
    if args.token_file:
        return Path(args.token_file).expanduser().read_text(encoding="utf-8").strip()
    return os.environ.get(args.token_env) or None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", choices=["ru", "io"], default=None, help="версия панели: где выпущен ключ")
    parser.add_argument("--base", default=None, help="база API, если не ru/io")
    parser.add_argument("--token-env", default="SERVERSPACE_TOKEN")
    parser.add_argument("--token-file")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--json", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("project")
    sub.add_parser("servers")
    sub.add_parser("locations")
    sub.add_parser("images")
    sub.add_parser("ssh-keys")
    card = sub.add_parser("server")
    card.add_argument("--id", required=True)

    price = sub.add_parser("price")
    for name in ("--location", "--image"):
        price.add_argument(name, required=True)
    for name in ("--cpu", "--ram-mb", "--disk-mb", "--bandwidth-mbps"):
        price.add_argument(name, type=int, required=True)

    create = sub.add_parser("create")
    create.add_argument("--name", required=True)
    create.add_argument("--location", required=True)
    create.add_argument("--image", required=True)
    for name in ("--cpu", "--ram-mb", "--disk-mb", "--bandwidth-mbps"):
        create.add_argument(name, type=int, required=True)
    create.add_argument("--ssh-key-id", type=int, action="append", default=[])
    create.add_argument("--tag", action="append", default=[])
    create.add_argument("--prefix", required=True)
    create.add_argument("--max-price", type=float, default=900.0)
    create.add_argument("--allow-expensive", action="store_true")
    create.add_argument("--wait", type=float, default=600.0)

    key_add = sub.add_parser("ssh-key-add")
    key_add.add_argument("--name", required=True)
    key_add.add_argument("--public-key-file", required=True)

    task = sub.add_parser("task")
    task.add_argument("--id", required=True)
    task.add_argument("--wait", type=float, default=0.0)

    power = sub.add_parser("power")
    power.add_argument("--id", required=True)
    power.add_argument("action", choices=["on", "off", "shutdown", "reboot", "reset"])

    rename = sub.add_parser("rename")
    rename.add_argument("--id", required=True)
    rename.add_argument("--name", required=True)

    resize = sub.add_parser("resize")
    resize.add_argument("--id", required=True)
    resize.add_argument("--cpu", type=int, required=True)
    resize.add_argument("--ram-mb", type=int, required=True)

    delete = sub.add_parser("delete")
    delete.add_argument("--id", required=True)
    delete.add_argument("--prefix", required=True)
    delete.add_argument("--confirm", action="store_true")
    delete.add_argument("--wait", type=float, default=300.0)

    raw = sub.add_parser("raw")
    raw.add_argument("method", choices=["GET", "POST", "PUT", "PATCH", "DELETE"])
    raw.add_argument("path")
    raw.add_argument("--body-file")

    args = parser.parse_args(argv)
    base = args.base or BASES.get(args.version or "ru", BASES["ru"])
    client = Client(base, resolve_token(args), dry_run=args.dry_run)
    try:
        if args.command == "project":
            emit(client.project(), args.json)
        elif args.command == "servers":
            emit([server_summary(item) for item in client.servers()], args.json)
        elif args.command == "server":
            emit(server_summary(client.server(args.id)), args.json)
        elif args.command == "locations":
            emit([{"id": item.get("id"), "allow_creating_servers": item.get("allow_creating_servers"),
                   "bandwidth_min": item.get("bandwidth_min"), "bandwidth_max": item.get("bandwidth_max"),
                   "system_volume_min": item.get("system_volume_min")} for item in client.locations()], args.json)
        elif args.command == "images":
            emit([{"id": item.get("id"), "location_id": item.get("location_id"), "allow_ssh_keys": item.get("allow_ssh_keys")}
                  for item in client.images()], args.json)
        elif args.command == "ssh-keys":
            emit(client.call("GET", "/ssh-keys"), args.json)
        elif args.command == "price":
            body = create_body("price", args.location, args.image, args.cpu, args.ram_mb, args.disk_mb, args.bandwidth_mbps, [], [])
            emit({"price": client.price(body)}, args.json)
        elif args.command == "create":
            check_prefix(args.name, args.prefix, "create")
            body = create_body(args.name, args.location, args.image, args.cpu, args.ram_mb, args.disk_mb,
                               args.bandwidth_mbps, args.ssh_key_id, args.tag)
            if args.dry_run:
                print(f"DRY-RUN POST {base}/api/v1/servers body={json.dumps(body, ensure_ascii=False)}")
                emit({"dry_run": True, "name": args.name}, args.json)
                return EXIT_OK
            project = client.project()
            if project.get("state") == "Blocked":
                raise GuardError("проект заблокирован: создание невозможно")
            servers = client.servers()
            existing = next((item for item in servers if item.get("name") == args.name), None)
            if existing:
                emit({"exists": True, **server_summary(existing)}, args.json)
                return EXIT_EXISTS
            location = next((item for item in client.locations() if item.get("id") == args.location), None)
            if not location:
                raise GuardError(f"локация «{args.location}» не найдена")
            validate_create(location, args.cpu, args.ram_mb, args.disk_mb, args.bandwidth_mbps)
            if not any(item.get("id") == args.image for item in client.images()):
                raise GuardError(f"образ «{args.image}» не найден в списке образов")
            cost = client.price(body)
            if cost > args.max_price and not args.allow_expensive:
                raise GuardError(f"цена {cost} выше предела {args.max_price}: нужно решение PM (--allow-expensive)")
            task_id = client.call("POST", "/servers", body).get("task_id")
            if not task_id:
                raise ApiError("POST", "/servers", 200, "в ответе нет task_id")
            result = client.wait_task(str(task_id), args.wait)
            if TASK_DONE.get(result.get("is_completed")) != "ok":
                emit({"task": result, "price": cost}, args.json)
                return EXIT_API
            server = next((item for item in client.servers() if item.get("name") == args.name), None)
            if not server:
                raise ApiError("GET", "/servers", 200, "задача завершена, но сервер с этим именем не найден")
            server = client.server(server["id"])
            emit({**server_summary(server), "price": cost}, args.json)
            if server.get("state") != "Active":
                return EXIT_API
        elif args.command == "ssh-key-add":
            keys = client.call("GET", "/ssh-keys").get("ssh_keys", [])
            existing = next((item for item in keys if item.get("name") == args.name), None)
            if existing:
                emit({"id": existing.get("id"), "name": args.name, "exists": True}, args.json)
                return EXIT_OK
            public_key = Path(args.public_key_file).expanduser().read_text(encoding="utf-8").strip()
            created = client.call("POST", "/ssh-keys", {"name": args.name, "public_key": public_key})
            emit({"id": created.get("id"), "name": args.name, "exists": False}, args.json)
        elif args.command == "task":
            result = client.wait_task(args.id, args.wait) if args.wait else client.task(args.id)
            emit(result, args.json)
        elif args.command == "power":
            client.call("POST", f"/servers/{args.id}/power/{args.action}")
            emit({"id": args.id, "action": args.action, "accepted": True}, args.json)
        elif args.command == "rename":
            client.call("PUT", f"/servers/{args.id}/name", {"name": args.name})
            emit(server_summary(client.server(args.id)), args.json)
        elif args.command == "resize":
            client.call("PUT", f"/servers/{args.id}", {"cpu": args.cpu, "ram_mb": args.ram_mb})
            emit(server_summary(client.server(args.id)), args.json)
        elif args.command == "delete":
            if not args.confirm:
                raise GuardError("удаление требует --confirm")
            if args.dry_run:
                print(f"DRY-RUN DELETE {base}/api/v1/servers/{args.id} (префикс {args.prefix} проверяется на реальном запуске)")
                emit({"dry_run": True, "id": args.id}, args.json)
                return EXIT_OK
            server = client.server(args.id)
            check_prefix(server.get("name", ""), args.prefix, "delete")
            task_id = client.call("DELETE", f"/servers/{args.id}").get("task_id")
            if task_id:
                client.wait_task(str(task_id), args.wait)
            emit({"id": args.id, "name": server.get("name"), "deleted": True}, args.json)
        elif args.command == "raw":
            body = json.loads(Path(args.body_file).read_text(encoding="utf-8")) if args.body_file else None
            emit(client.call(args.method, args.path, body), args.json)
        return EXIT_OK
    except GuardError as error:
        print(f"ОТКАЗ: {error}", file=sys.stderr)
        return EXIT_GUARD
    except TimeoutError as error:
        print(f"ТАЙМАУТ: {error}", file=sys.stderr)
        return EXIT_TIMEOUT
    except ApiError as error:
        print(f"ОШИБКА API: {error}", file=sys.stderr)
        return EXIT_API


if __name__ == "__main__":
    raise SystemExit(main())
