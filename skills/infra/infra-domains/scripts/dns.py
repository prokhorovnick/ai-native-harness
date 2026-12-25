#!/usr/bin/env python3
"""Домены и DNS-записи Timeweb Cloud: inspect, plan, apply, verify.

Токен — только из переменной окружения `REGISTRAR_TOKEN` (или `TIMEWEB_TOKEN`); значение не печатается.
Операции идемпотентны: повторный `apply` не создаёт дубликат поддомена и не плодит записи.

Использование:
    python3 dns.py inspect --domain <зона> [--subdomain <имя>]
    python3 dns.py plan --domain <зона> --subdomain <имя> --type A --value <адрес> [--ttl 600]
    python3 dns.py apply --domain <зона> --subdomain <имя> --type A --value <адрес> [--ttl 600]
    python3 dns.py verify --domain <зона> --subdomain <имя> --type A --value <адрес> [--resolver 8.8.8.8]
Коды возврата: 0 — успех; 1 — API или проверка не прошли; 2 — нет токена или неверные аргументы.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request

BASE = "https://api.timeweb.cloud"
RECORD_TYPES = ("A", "AAAA", "CNAME", "TXT", "MX", "NS", "SRV", "CAA")


def token_from_env() -> str:
    return (os.environ.get("REGISTRAR_TOKEN") or os.environ.get("TIMEWEB_TOKEN") or "").strip()


def call(method: str, path: str, token: str, body: dict | None = None, timeout: float = 30.0) -> tuple[int, object]:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(BASE + path, data=data, method=method,
                                     headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode(errors="replace")
            return response.status, (json.loads(raw) if raw.strip() else {})
    except urllib.error.HTTPError as error:
        raw = error.read().decode(errors="replace")
        try:
            return error.code, json.loads(raw)
        except ValueError:
            return error.code, raw[:500]
    except (urllib.error.URLError, OSError) as error:
        return 0, str(error)


def record_value(record: dict) -> str:
    data = record.get("data")
    if isinstance(data, dict) and data.get("value") is not None:
        return str(data["value"])
    value = record.get("value")
    if isinstance(value, dict):
        return str(value.get("value", ""))
    return str(value or "")


def record_view(record: dict) -> dict:
    return {"id": record.get("id"), "type": record.get("type"), "value": record_value(record), "ttl": record.get("ttl")}


def read_subdomains(domain: str, token: str) -> tuple[int, list[str], object]:
    status, payload = call("GET", f"/api/v1/domains/{domain}", token)
    if status != 200 or not isinstance(payload, dict):
        return status, [], payload
    data = payload.get("domain") or payload.get("domains") or payload
    names = [str(item.get("name", item.get("fqdn", ""))) for item in (data.get("subdomains") or []) if isinstance(item, dict)]
    return status, names, payload


def read_records(fqdn: str, token: str) -> tuple[int, list[dict], object]:
    status, payload = call("GET", f"/api/v2/domains/{fqdn}/dns-records", token)
    if status != 200 or not isinstance(payload, dict):
        return status, [], payload
    return status, [item for item in (payload.get("dns_records") or payload.get("records") or []) if isinstance(item, dict)], payload


def plan(domain: str, subdomain: str, record_type: str, value: str, token: str) -> tuple[dict, int]:
    """Что будет сделано: создание поддомена, создание или обновление записи. Без мутаций."""
    fqdn = f"{subdomain}.{domain}"
    status, names, payload = read_subdomains(domain, token)
    if status != 200:
        return {"ok": False, "error": payload, "http": status}, 1
    exists = subdomain in names or fqdn in names
    actions = [{"action": "subdomain", "name": subdomain, "state": "exists" if exists else "create"}]
    if not exists:  # записей ещё нет: поддомен создаётся вместе с первой записью
        actions.append({"action": "record", "type": record_type, "value": value, "state": "create"})
        return {"ok": True, "domain": domain, "fqdn": fqdn, "noop": False, "actions": actions}, 0
    status, records, payload = read_records(fqdn, token)
    if status != 200:
        return {"ok": False, "error": payload, "http": status, "fqdn": fqdn}, 1
    same_type = [record for record in records if record.get("type") == record_type]
    exact = next((record for record in same_type if record_value(record) == value), None)
    if exact:
        actions.append({"action": "record", "type": record_type, "value": value, "state": "exists", "id": exact.get("id")})
    elif record_type in ("A", "AAAA", "CNAME") and same_type:
        actions.append({"action": "record", "type": record_type, "value": value, "state": "update", "id": same_type[0].get("id"),
                        "from": record_value(same_type[0])})
    else:
        actions.append({"action": "record", "type": record_type, "value": value, "state": "create"})
    return {"ok": True, "domain": domain, "fqdn": fqdn, "noop": all(item["state"] == "exists" for item in actions), "actions": actions}, 0


def apply(domain: str, subdomain: str, record_type: str, value: str, ttl: int, token: str) -> tuple[dict, int]:
    """Выполнить план идемпотентно."""
    result, code = plan(domain, subdomain, record_type, value, token)
    if code != 0:
        return result, code
    fqdn = result["fqdn"]
    done: list[dict] = []
    for item in result["actions"]:
        if item["state"] == "exists":
            continue
        if item["action"] == "subdomain":
            status, payload = call("POST", f"/api/v1/domains/{domain}/subdomains/{subdomain}", token)
        elif item["state"] == "update":
            status, payload = call("PATCH", f"/api/v2/domains/{fqdn}/dns-records/{item['id']}", token,
                                   {"type": record_type, "value": value, "ttl": ttl})
        else:
            status, payload = call("POST", f"/api/v2/domains/{fqdn}/dns-records", token, {"type": record_type, "value": value})
        done.append({**item, "http": status})
        if status not in (200, 201, 204):
            return {**result, "ok": False, "done": done, "error": payload}, 1
    return {**result, "done": done, "noop": not done}, 0


def resolver_values(fqdn: str, record_type: str, resolver: str) -> tuple[list[str], str | None]:
    """Значения записи у публичного резолвера. `dig` недоступен — проверка пропускается."""
    if not shutil.which("dig"):
        return [], "dig не найден: проверка резолвером пропущена"
    proc = subprocess.run(["dig", "+short", "+time=3", "+tries=1", f"@{resolver}", fqdn, record_type], capture_output=True, text=True, timeout=15)
    if proc.returncode != 0:
        return [], proc.stderr.strip()[:200] or "dig завершился с ошибкой"
    return [line.strip().strip('"') for line in proc.stdout.splitlines() if line.strip()], None


def verify(domain: str, subdomain: str, record_type: str, value: str, resolver: str | None, token: str) -> tuple[dict, int]:
    """Фактическое состояние: запись в API и, при указании резолвера, в публичном DNS."""
    fqdn = f"{subdomain}.{domain}"
    status, records, payload = read_records(fqdn, token)
    if status != 200:
        return {"ok": False, "fqdn": fqdn, "http": status, "error": payload}, 1
    api_ok = any(record.get("type") == record_type and record_value(record) == value for record in records)
    result = {"fqdn": fqdn, "api": api_ok, "records": [record_view(record) for record in records]}
    if resolver:
        values, error = resolver_values(fqdn, record_type, resolver)
        result["resolver"] = {"server": resolver, "values": values, "ok": value in values, "error": error}
    result["ok"] = api_ok and result.get("resolver", {"ok": True})["ok"]
    return result, 0 if result["ok"] else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("inspect", "plan", "apply", "verify"))
    parser.add_argument("--domain", required=True)
    parser.add_argument("--subdomain")
    parser.add_argument("--type", dest="record_type", default="A", choices=RECORD_TYPES)
    parser.add_argument("--value")
    parser.add_argument("--ttl", type=int, default=600)
    parser.add_argument("--resolver", default=None, help="публичный резолвер для verify, например 8.8.8.8")
    args = parser.parse_args(argv)
    if args.command != "inspect" and (not args.subdomain or not args.value):
        parser.error("для plan, apply и verify нужны --subdomain и --value")
    token = token_from_env()
    if not token:
        print("нет токена: REGISTRAR_TOKEN (или TIMEWEB_TOKEN) в окружении", file=sys.stderr)
        return 2
    if args.command == "inspect":
        status, names, payload = read_subdomains(args.domain, token)
        if status != 200:
            print(json.dumps({"ok": False, "http": status, "error": payload}, ensure_ascii=False, indent=2))
            return 1
        result: dict = {"domain": args.domain, "subdomains": names}
        if args.subdomain:
            status, records, payload = read_records(f"{args.subdomain}.{args.domain}", token)
            if status != 200:
                print(json.dumps({"ok": False, "http": status, "error": payload}, ensure_ascii=False, indent=2))
                return 1
            result["records"] = [record_view(record) for record in records]
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    if args.command == "plan":
        result, code = plan(args.domain, args.subdomain, args.record_type, args.value, token)
    elif args.command == "apply":
        result, code = apply(args.domain, args.subdomain, args.record_type, args.value, args.ttl, token)
    else:
        result, code = verify(args.domain, args.subdomain, args.record_type, args.value, args.resolver, token)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
