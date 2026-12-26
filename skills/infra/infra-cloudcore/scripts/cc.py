#!/usr/bin/env python3
"""CloudCore и другие хостеры с OpenStack API: операции над серверами.

Вход, список ресурсов, создание сервера с ожиданием, питание, удаление, консоль.
Учётные данные — переменные окружения OS_* или файл `--secrets` (JSON, права 0600):
os_auth_url, os_username, os_password, os_project_id или os_project_name,
os_region, os_user_domain, os_project_domain_id. Значения секретов не печатаются.

Ограничения:
- создание и удаление требуют `--prefix`: имя сервера должно начинаться с префикса продукта;
- создание не создаёт дубль: сервер с таким именем уже есть — выход с кодом 3;
- удаление требует `--confirm`;
- `--dry-run` печатает запросы и ничего не отправляет.

Коды возврата: 0 — успех; 1 — ошибка API или входа; 2 — нарушены ограничения;
3 — сервер уже существует; 4 — ожидание истекло.
"""
from __future__ import annotations

import argparse
import ipaddress
import base64
import json
import os
import socket
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

EXIT_OK, EXIT_API, EXIT_GUARD, EXIT_EXISTS, EXIT_TIMEOUT = 0, 1, 2, 3, 4
ACTIVE_STATES = ("ACTIVE",)


class ApiError(RuntimeError):
    def __init__(self, method: str, url: str, status: int, body: str):
        super().__init__(f"{method} {url} → HTTP {status}: {body[:400]}")
        self.status = status


class GuardError(RuntimeError):
    pass


def load_credentials(args: argparse.Namespace) -> dict:
    data: dict = {}
    if args.secrets:
        path = Path(args.secrets).expanduser()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise GuardError(f"профиль доступа {path} недоступен: {error}") from error
    env = os.environ
    creds = {
        "auth_url": data.get("os_auth_url") or env.get("OS_AUTH_URL", ""),
        "username": data.get("os_username") or env.get("OS_USERNAME", ""),
        "password": data.get("os_password") or env.get("OS_PASSWORD", ""),
        "project_id": data.get("os_project_id") or env.get("OS_PROJECT_ID", ""),
        "project_name": data.get("os_project_name") or env.get("OS_PROJECT_NAME", ""),
        "region": data.get("os_region") or env.get("OS_REGION_NAME", ""),
        "user_domain": data.get("os_user_domain") or env.get("OS_USER_DOMAIN_NAME", "Default"),
        "project_domain_id": data.get("os_project_domain_id") or env.get("OS_PROJECT_DOMAIN_ID", "default"),
        "interface": data.get("os_interface") or env.get("OS_INTERFACE", "public"),
    }
    if args.password_file:
        creds["password"] = Path(args.password_file).expanduser().read_text(encoding="utf-8").strip()
    missing = [name for name in ("auth_url", "username", "password") if not creds[name]]
    if not creds["project_id"] and not creds["project_name"]:
        missing.append("os_project_id|os_project_name")
    if missing:
        raise GuardError("нет обязательных полей профиля: " + ", ".join(missing))
    creds["auth_url"] = creds["auth_url"].rstrip("/")
    if not creds["auth_url"].endswith("/v3"):
        creds["auth_url"] += "/v3"
    return creds


def http(method: str, url: str, token: str | None = None, body: dict | None = None, timeout: float = 60.0):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method=method)
    request.add_header("Content-Type", "application/json")
    if token:
        request.add_header("X-Auth-Token", token)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
            headers = dict(response.headers)
            payload = json.loads(raw) if raw else {}
            return payload, headers
    except urllib.error.HTTPError as error:
        raise ApiError(method, url, error.code, error.read().decode(errors="replace")) from error
    except urllib.error.URLError as error:
        raise ApiError(method, url, 0, f"сеть недоступна: {error.reason}") from error


class Client:
    def __init__(self, creds: dict, dry_run: bool = False, transport=None, http_timeout: float = 60.0):
        self.creds = creds
        self.dry_run = dry_run
        self.transport = transport or http
        self.http_timeout = http_timeout
        self.token: str | None = None
        self.catalog: list[dict] = []
        self.project: dict = {}
        self.expires_at: str = ""

    # ---- вход и каталог
    def authenticate(self) -> None:
        scope = {"project": {"id": self.creds["project_id"]}} if self.creds["project_id"] else {
            "project": {"name": self.creds["project_name"], "domain": {"id": self.creds["project_domain_id"]}}
        }
        body = {
            "auth": {
                "identity": {
                    "methods": ["password"],
                    "password": {
                        "user": {
                            "name": self.creds["username"],
                            "domain": {"name": self.creds["user_domain"]},
                            "password": self.creds["password"],
                        }
                    },
                },
                "scope": scope,
            }
        }
        url = self.creds["auth_url"] + "/auth/tokens"
        if self.dry_run:
            print(f"DRY-RUN POST {url} (тело без пароля: {json.dumps({**body, 'auth': '…'}, ensure_ascii=False)})")
            self.token, self.catalog, self.project = "dry-run", [], {"name": self.creds["project_name"], "id": self.creds["project_id"]}
            return
        payload, headers = self.transport("POST", url, None, body)
        self.token = headers.get("X-Subject-Token") or headers.get("x-subject-token")
        if not self.token:
            raise ApiError("POST", url, 200, "нет заголовка X-Subject-Token")
        token = payload["token"]
        self.catalog = token.get("catalog", [])
        self.project = token.get("project", {})
        self.expires_at = token.get("expires_at", "")

    def endpoint(self, service_type: str) -> str:
        for service in self.catalog:
            if service.get("type") != service_type:
                continue
            endpoints = [item for item in service.get("endpoints", []) if item.get("interface") == self.creds["interface"]]
            region = self.creds["region"]
            for item in endpoints:
                if region and (item.get("region") or item.get("region_id")) == region:
                    return item["url"].rstrip("/")
            if endpoints:
                return endpoints[0]["url"].rstrip("/")
        raise ApiError("GET", f"catalog:{service_type}", 0, f"в каталоге нет сервиса {service_type}")

    def call(self, method: str, service: str, path: str, body: dict | None = None):
        if self.dry_run:
            print(f"DRY-RUN {method} {service}{path}" + (f" body={json.dumps(body, ensure_ascii=False)}" if body is not None else ""))
            return {"dry_run": True}
        if self.token is None:
            self.authenticate()
        url = self.creds["auth_url"] + path if service == "identity" else self.endpoint(service) + path
        payload, _ = self.transport(method, url, self.token, body, timeout=self.http_timeout)
        return payload

    # ---- чтение
    def servers(self) -> list[dict]:
        return self.call("GET", "compute", "/servers/detail").get("servers", [])

    def server(self, server_id: str) -> dict:
        return self.call("GET", "compute", f"/servers/{server_id}")["server"]

    def find_by_name(self, name: str) -> dict | None:
        """Живой сервер с таким именем. Удалённый (DELETED) дублем не считается:
        Nova ещё какое-то время отдаёт его в списке, и имя можно использовать снова."""
        return next((item for item in self.servers()
                     if item.get("name") == name and item.get("status") != "DELETED"), None)

    def flavors(self) -> list[dict]:
        return self.call("GET", "compute", "/flavors/detail").get("flavors", [])

    def images(self) -> list[dict]:
        return self.call("GET", "image", "/v2/images?limit=500").get("images", [])

    def networks(self) -> list[dict]:
        return self.call("GET", "network", "/v2.0/networks").get("networks", [])

    def keypairs(self) -> list[dict]:
        payload = self.call("GET", "compute", "/os-keypairs")
        return [item.get("keypair", item) for item in payload.get("keypairs", [])]

    # Группы безопасности — через Neutron: устаревшие адреса Nova (`/os-security-groups`,
    # `/os-security-group-rules`) в CloudCore не работают (список правил — 404, создание — 400),
    # а в описании группы CloudCore не заполняет поле `rules` — правила читаются отдельным списком.
    def secgroups(self) -> list[dict]:
        groups = self.call("GET", "network", "/v2.0/security-groups").get("security_groups", [])
        rules = self.secgroup_rules()
        for group in groups:
            group["rules"] = [rule for rule in rules if rule.get("security_group_id") == group.get("id")]
        return groups

    def keypair_create(self, name: str, public_key: str) -> dict:
        return self.call("POST", "compute", "/os-keypairs", {"keypair": {"name": name, "public_key": public_key}}).get("keypair", {})

    def secgroup_create(self, name: str, description: str) -> dict:
        return self.call("POST", "network", "/v2.0/security-groups",
                         {"security_group": {"name": name, "description": description}}).get("security_group", {})

    def secgroup_rules(self, group_id: str | None = None) -> list[dict]:
        path = "/v2.0/security-group-rules"
        if group_id:
            path += f"?security_group_id={group_id}"
        return self.call("GET", "network", path).get("security_group_rules", [])

    def secgroup_rule_create(self, group_id: str, protocol: str, port_min: int | None, port_max: int | None, cidr: str) -> dict:
        rule = {"security_group_id": group_id, "direction": "ingress", "protocol": protocol, "remote_ip_prefix": cidr}
        if port_min is not None:
            rule["port_range_min"] = port_min
            rule["port_range_max"] = port_max
        return self.call("POST", "network", "/v2.0/security-group-rules", {"security_group_rule": rule}).get("security_group_rule", {})

    def limits(self) -> dict:
        return self.call("GET", "compute", "/limits").get("limits", {}).get("absolute", {})

    # ---- мутации
    def create_server(self, name: str, flavor: str, image: str, network: str, keypair: str | None,
                      secgroups: list[str], user_data: str | None, metadata: dict) -> dict:
        if self.dry_run:
            body = self._server_body(name, f"<флейвор {flavor}>", f"<образ {image}>", f"<сеть {network}>", keypair, secgroups, user_data, metadata)
            print(f"DRY-RUN POST compute/servers body={json.dumps(body, ensure_ascii=False)}")
            return {"id": "dry-run", "name": name, "status": "DRY-RUN", "addresses": {}}
        flavor_item = next((item for item in self.flavors() if item.get("name") == flavor), None)
        if not flavor_item:
            raise GuardError(f"флейвор «{flavor}» не найден")
        image_item = next((item for item in self.images() if item.get("name") == image and item.get("status") == "active"), None)
        if not image_item:
            raise GuardError(f"активный образ «{image}» не найден")
        network_item = next((item for item in self.networks() if item.get("name") == network), None)
        if not network_item:
            raise GuardError(f"сеть «{network}» не найдена")
        body = self._server_body(name, flavor_item["id"], image_item["id"], network_item["id"], keypair, secgroups, user_data, metadata)
        return self.call("POST", "compute", "/servers", body).get("server", {})

    @staticmethod
    def _server_body(name: str, flavor_ref: str, image_ref: str, network_ref: str, keypair: str | None,
                     secgroups: list[str], user_data: str | None, metadata: dict) -> dict:
        server: dict = {
            "name": name,
            "flavorRef": flavor_ref,
            "imageRef": image_ref,
            "networks": [{"uuid": network_ref}],
            "metadata": metadata,
        }
        if keypair:
            server["key_name"] = keypair
        if secgroups:
            server["security_groups"] = [{"name": group} for group in secgroups]
        if user_data:
            server["user_data"] = base64.b64encode(user_data.encode()).decode()
        return {"server": server}

    def wait(self, server_id: str, states: tuple[str, ...], timeout: float, interval: float = 5.0) -> dict:
        deadline = time.time() + timeout
        last: dict = {}
        while time.time() < deadline:
            last = self.server(server_id)
            if last.get("status") in states or last.get("status") == "ERROR":
                return last
            time.sleep(interval)
        raise TimeoutError(f"сервер {server_id} не перешёл в {states} за {timeout:.0f} с; последний статус {last.get('status')}")

    def power(self, server_id: str, action: str) -> dict:
        bodies = {
            "on": {"os-start": None},
            "off": {"os-stop": None},
            "reboot": {"reboot": {"type": "SOFT"}},
            "hard-reboot": {"reboot": {"type": "HARD"}},
        }
        return self.call("POST", "compute", f"/servers/{server_id}/action", bodies[action])

    def delete(self, server_id: str) -> None:
        self.call("DELETE", "compute", f"/servers/{server_id}")

    def console(self, server_id: str) -> dict:
        return self.call("POST", "compute", f"/servers/{server_id}/action", {"os-getVNCConsole": {"type": "novnc"}}).get("console", {})


# ---------------------------------------------------------------- вывод


def ipv4(server: dict) -> list[str]:
    addresses = server.get("addresses") or {}
    return [item["addr"] for values in addresses.values() for item in values if ":" not in item.get("addr", ":")]


def emit(data, as_json: bool) -> None:
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    elif isinstance(data, list):
        for item in data:
            print(" ".join(f"{key}={value}" for key, value in item.items()))
    elif isinstance(data, dict):
        for key, value in data.items():
            print(f"{key}={value}")
    else:
        print(data)


def parse_rule(text: str) -> tuple[str, int | None, int | None]:
    """`tcp:22`, `tcp:8000-9000`, `icmp` → (протокол, порт от, порт до)."""
    protocol, _, ports = text.partition(":")
    protocol = protocol.lower()
    if protocol not in ("tcp", "udp", "icmp"):
        raise GuardError(f"неизвестный протокол правила «{text}»")
    if not ports:
        return protocol, None, None
    low, _, high = ports.partition("-")
    try:
        port_min = int(low)
        port_max = int(high) if high else port_min
    except ValueError as error:
        raise GuardError(f"неверные порты правила «{text}»") from error
    return protocol, port_min, port_max


def check_prefix(name: str, prefix: str | None, action: str) -> None:
    if not prefix:
        raise GuardError(f"для действия «{action}» нужен --prefix: граница продукта")
    if not name.startswith(prefix):
        raise GuardError(f"имя «{name}» не начинается с префикса «{prefix}»: действие «{action}» отклонено")


def check_cidr(value: str | None, source: str) -> str:
    """Адрес источника правила безопасности: обязателен и проверяется до сетевых изменений.

    Правило без явного адреса не создаётся: открывать доступ всем по умолчанию нельзя,
    а подставлять чужой адрес вместо отсутствующего — значит выдумывать доступ.
    """
    text = (value or "").strip()
    if not text:
        raise GuardError(f"{source}: нужен адрес источника (CIDR); без явного адреса правила не создаются")
    try:
        network = ipaddress.ip_network(text, strict=False)
    except ValueError as error:
        raise GuardError(f"{source}: неверный CIDR «{text}»") from error
    if network.version != 4:
        raise GuardError(f"{source}: поддерживается только IPv4, получено «{text}»")
    return text


def parse_group_rule(text: str) -> tuple[str, tuple[str, int | None, int | None], str]:
    """`<группа>=tcp:22@<cidr>` → (группа, (протокол, порт от, порт до), cidr)."""
    group, _, rest = text.partition("=")
    rule, _, cidr = rest.partition("@")
    if not group.strip() or not rule.strip():
        raise GuardError(f"правило «{text}»: ожидается ГРУППА=протокол[:порты][@cidr]")
    protocol, port_min, port_max = parse_rule(rule)
    return group.strip(), (protocol, port_min, port_max), check_cidr(cidr, f"правило «{text}»")


def format_rule(protocol: str, port_min: int | None, port_max: int | None, cidr: str) -> str:
    ports = "" if port_min is None else f":{port_min}" + (f"-{port_max}" if port_max != port_min else "")
    return f"{protocol}{ports}@{cidr}"


def rule_exists(rules: list[dict], protocol: str, port_min: int | None, port_max: int | None, cidr: str) -> bool:
    return any(item.get("direction", "ingress") == "ingress" and item.get("protocol") == protocol
               and item.get("port_range_min") == port_min and item.get("port_range_max") == port_max
               and item.get("remote_ip_prefix") == cidr and not item.get("remote_group_id")
               for item in rules)


def plan_actions(client: Client, args) -> dict:
    """Что будет сделано для создания сервера: без мутаций, по фактическому состоянию."""
    check_prefix(args.name, args.prefix, args.command)
    flavors = {item["name"]: item for item in client.flavors()}
    images = {item["name"]: item for item in client.images() if item.get("status") == "active"}
    networks = {item["name"]: item for item in client.networks()}
    for label, value, table in (("флейвор", args.flavor, flavors), ("активный образ", args.image, images), ("сеть", args.network, networks)):
        if value not in table:
            raise GuardError(f"{label} «{value}» не найден")
    rules = [parse_group_rule(item) for item in args.rule]
    groups = {item.get("name"): item for item in client.secgroups()}
    keypairs = {item.get("name") for item in client.keypairs()}
    actions: list[dict] = []
    if args.keypair:
        if args.keypair in keypairs:
            actions.append({"action": "keypair", "name": args.keypair, "state": "exists"})
        elif args.keypair_file:
            actions.append({"action": "keypair", "name": args.keypair, "state": "import", "source": args.keypair_file})
        else:
            raise GuardError(f"ключевой пары «{args.keypair}» нет, а --keypair-file не указан")
    for group in args.secgroup:
        if group in groups:
            actions.append({"action": "secgroup", "name": group, "state": "exists"})
        elif any(item[0] == group for item in rules):
            actions.append({"action": "secgroup", "name": group, "state": "create"})
        else:
            raise GuardError(f"группа безопасности «{group}» не найдена, а правил для неё не задано")
    for group, (protocol, port_min, port_max), cidr in rules:
        if not rule_exists(groups.get(group, {}).get("rules") or [], protocol, port_min, port_max, cidr):
            actions.append({"action": "secgroup-rule", "group": group, "rule": format_rule(protocol, port_min, port_max, cidr), "state": "add"})
    existing = client.find_by_name(args.name)
    if existing:
        actions.append({"action": "server", "name": args.name, "state": "exists", "id": existing.get("id"), "status": existing.get("status")})
    else:
        actions.append({"action": "server", "name": args.name, "state": "create", "flavor": args.flavor, "image": args.image,
                        "network": args.network, "keypair": args.keypair, "secgroups": list(args.secgroup)})
    return {"name": args.name, "noop": all(item["state"] == "exists" for item in actions), "actions": actions}


def apply_actions(client: Client, args) -> tuple[dict, int]:
    """Выполнить план: ключевая пара, группы и правила, сервер. Повторный запуск ничего не дублирует."""
    plan = plan_actions(client, args)
    done: list[dict] = []
    groups = {item.get("name"): item for item in client.secgroups()}
    for item in plan["actions"]:
        if item["state"] == "exists":
            continue
        if item["action"] == "keypair":
            public_key = Path(args.keypair_file).expanduser().read_text(encoding="utf-8").strip()
            created = client.keypair_create(item["name"], public_key)
            done.append({**item, "fingerprint": created.get("fingerprint")})
        elif item["action"] == "secgroup":
            group = client.secgroup_create(item["name"], f"infra-cloudcore: {item['name']}")
            groups[item["name"]] = group
            done.append({**item, "id": group.get("id")})
        elif item["action"] == "secgroup-rule":
            protocol, port_min, port_max = parse_rule(item["rule"].split("@", 1)[0])
            client.secgroup_rule_create(groups[item["group"]]["id"], protocol, port_min, port_max, item["rule"].split("@", 1)[1])
            done.append(item)
        elif item["action"] == "server":
            metadata = {"managed_by": "infra-cloudcore"}
            for pair in args.meta:
                key, _, value = pair.partition("=")
                metadata[key] = value
            user_data = Path(args.user_data).read_text(encoding="utf-8") if args.user_data else None
            try:
                server = client.create_server(args.name, args.flavor, args.image, args.network, args.keypair, args.secgroup, user_data, metadata)
            except ApiError as error:
                if error.status != 409:
                    raise
                server = client.find_by_name(args.name)
                if not server:
                    raise
            server = client.wait(server["id"], ACTIVE_STATES, args.wait)
            done.append({**item, "id": server.get("id"), "status": server.get("status"), "ipv4": ipv4(server)})
            if server.get("status") != "ACTIVE":
                return {"name": args.name, "done": done, "fault": server.get("fault")}, EXIT_API
    server = client.find_by_name(args.name) or {}
    return {"name": args.name, "done": done, "id": server.get("id"), "status": server.get("status"), "ipv4": ipv4(server),
            "noop": not done}, EXIT_OK


def tcp_open(address: str, port: int, timeout: float) -> bool:
    try:
        with socket.create_connection((address, port), timeout=timeout):
            return True
    except OSError:
        return False


def verify_server(client: Client, name: str, tcp_ports: list[int], timeout: float) -> dict:
    """Фактическое состояние сервера и доступность портов из точки работы агента."""
    server = client.find_by_name(name)
    if not server:
        return {"ok": False, "name": name, "error": "сервер не найден"}
    detail = client.server(server["id"])
    flavors = {item["id"]: item["name"] for item in client.flavors()}
    images = {item["id"]: item["name"] for item in client.images()}
    groups = {item.get("name"): item for item in client.secgroups()}
    addresses = detail.get("addresses") or {}
    result = {
        "name": name, "id": detail.get("id"), "status": detail.get("status"), "ipv4": ipv4(detail),
        "flavor": flavors.get((detail.get("flavor") or {}).get("id")), "image": images.get((detail.get("image") or {}).get("id")),
        "keypair": detail.get("key_name"), "networks": sorted(addresses),
        "secgroups": [{"name": item.get("name"),
                       "rules": [format_rule(rule.get("protocol"), rule.get("port_range_min"), rule.get("port_range_max"),
                                             rule.get("remote_ip_prefix") or "") for rule in (groups.get(item.get("name"), {}).get("rules") or [])]}
                      for item in detail.get("security_groups", [])],
    }
    checks = [{"address": address, "port": port, "open": tcp_open(address, port, timeout)} for port in tcp_ports for address in result["ipv4"]]
    result["tcp"] = checks
    result["ok"] = result["status"] == "ACTIVE" and all(item["open"] for item in checks)
    return result


def inspect(client: Client, prefix: str | None) -> dict:
    """Сводный инвентарь: серверы с флейворами, образами, сетями и группами; квота и использование."""
    servers = client.servers()
    flavors = {item["id"]: item for item in client.flavors()}
    images = {item["id"]: item["name"] for item in client.images()}
    rows = []
    for item in servers:
        if prefix and not item.get("name", "").startswith(prefix):
            continue
        flavor = flavors.get((item.get("flavor") or {}).get("id"), {})
        rows.append({"name": item.get("name"), "id": item.get("id"), "status": item.get("status"), "ipv4": ipv4(item),
                     "flavor": flavor.get("name"), "vcpus": flavor.get("vcpus"), "ram_mb": flavor.get("ram"),
                     "image": images.get((item.get("image") or {}).get("id")), "keypair": item.get("key_name"),
                     "secgroups": [group.get("name") for group in item.get("security_groups", [])],
                     "networks": sorted(item.get("addresses") or {})})
    used = {"instances": len(servers), "cores": sum(flavors.get((item.get("flavor") or {}).get("id"), {}).get("vcpus") or 0 for item in servers),
            "ram_mb": sum(flavors.get((item.get("flavor") or {}).get("id"), {}).get("ram") or 0 for item in servers)}
    return {"servers": rows, "used": used, "quota": {key: value for key, value in sorted(client.limits().items()) if key.startswith("maxTotal")},
            "networks": [{"name": item["name"], "id": item["id"], "external": bool(item.get("router:external"))} for item in client.networks()],
            "secgroups": [{"name": item.get("name"), "id": item.get("id"), "rules": len(item.get("rules") or [])} for item in client.secgroups()],
            "keypairs": sorted(item.get("name") for item in client.keypairs())}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--secrets", help="JSON с профилем доступа (0600)")
    parser.add_argument("--password-file", help="файл только с паролем (0600)")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--http-timeout", type=float, default=60.0, help="таймаут одного запроса к API, с")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("auth")
    for name in ("servers", "flavors", "images", "networks", "keypairs", "secgroups", "quota"):
        item = sub.add_parser(name)
        if name == "servers":
            item.add_argument("--prefix")

    create = sub.add_parser("create")
    create.add_argument("--name", required=True)
    create.add_argument("--flavor", required=True)
    create.add_argument("--image", required=True)
    create.add_argument("--network", required=True)
    create.add_argument("--keypair")
    create.add_argument("--secgroup", action="append", default=[])
    create.add_argument("--user-data", help="файл cloud-config")
    create.add_argument("--meta", action="append", default=[], help="ключ=значение")
    create.add_argument("--prefix", required=True)
    create.add_argument("--wait", type=float, default=600.0)

    wait = sub.add_parser("wait")
    wait.add_argument("--id", required=True)
    wait.add_argument("--timeout", type=float, default=600.0)

    power = sub.add_parser("power")
    power.add_argument("--id", required=True)
    power.add_argument("action", choices=["on", "off", "reboot", "hard-reboot"])

    delete = sub.add_parser("delete")
    delete.add_argument("--id", required=True)
    delete.add_argument("--prefix", required=True)
    delete.add_argument("--confirm", action="store_true")

    keypair = sub.add_parser("keypair-ensure")
    keypair.add_argument("--name", required=True)
    keypair.add_argument("--public-key-file", required=True)

    secgroup = sub.add_parser("secgroup-ensure")
    secgroup.add_argument("--name", required=True)
    secgroup.add_argument("--rule", action="append", required=True, help="tcp:22 | tcp:8000-9000 | icmp")
    secgroup.add_argument("--cidr", help="адрес источника правил (CIDR), обязателен")
    secgroup.add_argument("--description", default="")

    inspect_parser = sub.add_parser("inspect")
    inspect_parser.add_argument("--prefix")

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--name", required=True)
    common.add_argument("--flavor", required=True)
    common.add_argument("--image", required=True)
    common.add_argument("--network", required=True)
    common.add_argument("--keypair")
    common.add_argument("--keypair-file", help="файл открытого ключа для импорта, если пары ещё нет")
    common.add_argument("--secgroup", action="append", default=[])
    common.add_argument("--rule", action="append", default=[], help="ГРУППА=протокол[:порты][@cidr]")
    common.add_argument("--user-data", help="файл cloud-config")
    common.add_argument("--meta", action="append", default=[], help="ключ=значение")
    common.add_argument("--prefix", required=True)
    sub.add_parser("plan", parents=[common])
    apply_parser = sub.add_parser("apply", parents=[common])
    apply_parser.add_argument("--wait", type=float, default=600.0)

    verify = sub.add_parser("verify")
    verify.add_argument("--name", required=True)
    verify.add_argument("--tcp", action="append", type=int, default=[], help="порт для проверки доступности")
    verify.add_argument("--timeout", type=float, default=5.0)

    console = sub.add_parser("console")
    console.add_argument("--id", required=True)
    console.add_argument("--out", help="файл для полного адреса консоли (0600)")

    args = parser.parse_args(argv)
    try:
        creds = load_credentials(args)
        client = Client(creds, dry_run=args.dry_run, http_timeout=args.http_timeout)
        if args.command == "auth":
            if args.dry_run:
                print(f"DRY-RUN POST {creds['auth_url']}/auth/tokens")
                emit({"dry_run": True, "auth_url": creds["auth_url"]}, args.json)
                return EXIT_OK
            client.authenticate()
            emit({"project": client.project.get("name"), "project_id": client.project.get("id"),
                  "region": creds["region"] or "не задан", "expires_at": client.expires_at,
                  "services": sorted({item.get("type") for item in client.catalog})}, args.json)
        elif args.command == "inspect":
            emit(inspect(client, args.prefix), args.json)
        elif args.command == "plan":
            emit(plan_actions(client, args), args.json)
        elif args.command == "apply":
            if args.dry_run:
                emit({**plan_actions(client, args), "dry_run": True}, args.json)
                return EXIT_OK
            result, code = apply_actions(client, args)
            emit(result, args.json)
            return code
        elif args.command == "verify":
            result = verify_server(client, args.name, args.tcp, args.timeout)
            emit(result, args.json)
            return EXIT_OK if result["ok"] else EXIT_API
        elif args.command == "servers":
            rows = [{"name": item.get("name"), "id": item.get("id"), "status": item.get("status"),
                     "ipv4": ",".join(ipv4(item))} for item in client.servers()
                    if not args.prefix or item.get("name", "").startswith(args.prefix)]
            emit(rows, args.json)
        elif args.command == "flavors":
            emit([{"name": item["name"], "vcpus": item["vcpus"], "ram_mb": item["ram"], "disk_gb": item["disk"], "id": item["id"]}
                  for item in sorted(client.flavors(), key=lambda x: (x["vcpus"], x["ram"], x["disk"]))], args.json)
        elif args.command == "images":
            emit([{"name": item["name"], "status": item["status"], "id": item["id"]} for item in sorted(client.images(), key=lambda x: x["name"])], args.json)
        elif args.command == "networks":
            emit([{"name": item["name"], "id": item["id"], "external": bool(item.get("router:external"))} for item in client.networks()], args.json)
        elif args.command == "keypairs":
            emit([{"name": item.get("name"), "fingerprint": item.get("fingerprint")} for item in client.keypairs()], args.json)
        elif args.command == "secgroups":
            emit([{"name": item.get("name"), "id": item.get("id"), "rules": len(item.get("rules", []))} for item in client.secgroups()], args.json)
        elif args.command == "keypair-ensure":
            existing = next((item for item in client.keypairs() if item.get("name") == args.name), None)
            if existing:
                emit({"name": args.name, "exists": True, "fingerprint": existing.get("fingerprint")}, args.json)
                return EXIT_OK
            public_key = Path(args.public_key_file).expanduser().read_text(encoding="utf-8").strip()
            created = client.keypair_create(args.name, public_key)
            emit({"name": args.name, "exists": False, "fingerprint": created.get("fingerprint")}, args.json)
        elif args.command == "secgroup-ensure":
            cidr = check_cidr(args.cidr, "--cidr")
            rules = [parse_rule(item) for item in args.rule]
            group = next((item for item in client.secgroups() if item.get("name") == args.name), None)
            created = group is None
            if group is None:
                group = client.secgroup_create(args.name, args.description or f"infra-cloudcore: {args.name}")
            group_id = group.get("id")
            current = client.secgroup_rules(group_id)
            added: list[str] = []
            for protocol, port_min, port_max in rules:
                exists = any(
                    item.get("protocol") == protocol
                    and item.get("port_range_min") == port_min
                    and item.get("port_range_max") == port_max
                    and item.get("remote_ip_prefix") == cidr
                    for item in current
                )
                if not exists:
                    client.secgroup_rule_create(group_id, protocol, port_min, port_max, cidr)
                    added.append(f"{protocol}:{port_min}-{port_max}" if port_min is not None else protocol)
            emit({"name": args.name, "id": group_id, "created": created, "rules_added": added}, args.json)
        elif args.command == "quota":
            emit({key: value for key, value in sorted(client.limits().items()) if key.startswith("maxTotal")}, args.json)
        elif args.command == "create":
            check_prefix(args.name, args.prefix, "create")
            if args.dry_run:
                metadata = {"managed_by": "infra-cloudcore"}
                for pair in args.meta:
                    key, _, value = pair.partition("=")
                    metadata[key] = value
                user_data = Path(args.user_data).read_text(encoding="utf-8") if args.user_data else None
                client.create_server(args.name, args.flavor, args.image, args.network, args.keypair, args.secgroup, user_data, metadata)
                emit({"dry_run": True, "name": args.name}, args.json)
                return EXIT_OK
            existing = client.find_by_name(args.name)
            if existing:
                emit({"exists": True, "id": existing["id"], "status": existing["status"], "ipv4": ",".join(ipv4(existing))}, args.json)
                return EXIT_EXISTS
            metadata = {"managed_by": "infra-cloudcore"}
            for pair in args.meta:
                key, _, value = pair.partition("=")
                metadata[key] = value
            user_data = Path(args.user_data).read_text(encoding="utf-8") if args.user_data else None
            server = client.create_server(args.name, args.flavor, args.image, args.network, args.keypair, args.secgroup, user_data, metadata)
            if args.dry_run:
                emit({"dry_run": True, "name": args.name}, args.json)
                return EXIT_OK
            server = client.wait(server["id"], ACTIVE_STATES, args.wait)
            if server.get("status") != "ACTIVE":
                emit({"id": server["id"], "status": server.get("status"), "fault": server.get("fault")}, args.json)
                return EXIT_API
            emit({"id": server["id"], "name": server["name"], "status": server["status"], "ipv4": ",".join(ipv4(server))}, args.json)
        elif args.command == "wait":
            server = client.wait(args.id, ACTIVE_STATES, args.timeout)
            emit({"id": server["id"], "status": server["status"], "ipv4": ",".join(ipv4(server))}, args.json)
            if server.get("status") != "ACTIVE":
                return EXIT_API
        elif args.command == "power":
            client.power(args.id, args.action)
            emit({"id": args.id, "action": args.action, "accepted": True}, args.json)
        elif args.command == "delete":
            if not args.confirm:
                raise GuardError("удаление требует --confirm")
            if args.dry_run:
                print(f"DRY-RUN DELETE compute/servers/{args.id} (префикс {args.prefix} проверяется на реальном запуске)")
                emit({"dry_run": True, "id": args.id}, args.json)
                return EXIT_OK
            server = client.server(args.id)
            check_prefix(server.get("name", ""), args.prefix, "delete")
            if args.dry_run:
                emit({"dry_run": True, "id": args.id, "name": server.get("name")}, args.json)
                return EXIT_OK
            client.delete(args.id)
            emit({"id": args.id, "name": server.get("name"), "deleted": True}, args.json)
        elif args.command == "console":
            console = client.console(args.id)
            url = console.get("url", "")
            host = url.split("/")[2] if "://" in url else ""
            if args.out and url:
                path = Path(args.out).expanduser()
                path.write_text(url, encoding="utf-8")
                os.chmod(path, 0o600)
            emit({"id": args.id, "host": host, "url_received": bool(url), "token": "скрыт"}, args.json)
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
