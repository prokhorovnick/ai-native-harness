#!/usr/bin/env python3
"""Создать поддомен и A-запись в Timeweb Cloud и проверить чтением через API.

Токен берётся только из переменной окружения TIMEWEB_TOKEN или REGISTRAR_TOKEN и не печатается.
При --save-token первым действием сохраняется в ~/.config/ai-native-secrets/timeweb.token (0600).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

BASE = "https://api.timeweb.cloud"
TOKEN_PATH = Path.home() / ".config" / "ai-native-secrets" / "timeweb.token"


def save_token(token: str) -> None:
    TOKEN_PATH.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_PATH.parent.chmod(0o700)
    tmp = TOKEN_PATH.with_suffix(".tmp")
    tmp.write_text(token + "\n", encoding="utf-8")
    tmp.chmod(0o600)
    tmp.replace(TOKEN_PATH)


def call(method: str, path: str, token: str, body: dict | None = None):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(
        BASE + path, data=data, method=method,
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read().decode(errors="replace")
            return response.status, (json.loads(raw) if raw.strip() else {})
    except urllib.error.HTTPError as error:
        raw = error.read().decode(errors="replace")
        try:
            payload = json.loads(raw)
        except ValueError:
            payload = raw[:500]
        return error.code, payload


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--domain", required=True)
    parser.add_argument("--subdomain", required=True)
    parser.add_argument("--ip", required=True)
    parser.add_argument("--skip-create", action="store_true")
    parser.add_argument("--save-token", action="store_true", help="сохранить токен в ~/.config/ai-native-secrets/timeweb.token (0600)")
    parser.add_argument("--dry-run", action="store_true", help="проверить аргументы без запросов и без токена")
    args = parser.parse_args()
    fqdn = f"{args.subdomain}.{args.domain}"
    if args.dry_run:
        print(json.dumps({"dry_run": True, "domain": args.domain, "subdomain": args.subdomain,
                          "fqdn": fqdn, "ip": args.ip, "token_path": str(TOKEN_PATH)}, ensure_ascii=False))
        return 0
    token = (os.environ.get("TIMEWEB_TOKEN") or os.environ.get("REGISTRAR_TOKEN") or "").strip()
    if not token:
        print("TIMEWEB_TOKEN не задан", file=sys.stderr)
        return 2
    if args.save_token:
        save_token(token)
    report = {"domain": args.domain, "subdomain": args.subdomain, "fqdn": fqdn, "ip": args.ip, "steps": []}

    status, payload = call("GET", f"/api/v1/domains/{args.domain}", token)
    report["steps"].append({"step": "прочитать домен", "http": status})
    if status != 200:
        report["error"] = payload
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1
    domain = payload.get("domain") or payload.get("domains") or payload
    subdomains = domain.get("subdomains") or []
    names = [str(item.get("name", item.get("fqdn", ""))) for item in subdomains]
    report["existing_subdomains"] = names
    exists = args.subdomain in names or fqdn in names
    report["steps"][-1]["exists"] = exists
    if not exists and not args.skip_create:
        status, payload = call("POST", f"/api/v1/domains/{args.domain}/subdomains/{args.subdomain}", token)
        report["steps"].append({"step": "создать поддомен", "http": status, "response": payload})
        if status not in (200, 201, 204):
            report["error"] = payload
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 1

    status, payload = call("GET", f"/api/v2/domains/{fqdn}/dns-records", token)
    report["steps"].append({"step": "прочитать записи поддомена", "http": status})
    if status != 200:
        report["error"] = payload
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1
    records = payload.get("dns_records") or payload.get("records") or []

    def record_value(record: dict) -> str:
        data = record.get("data") or {}
        if isinstance(data, dict) and data.get("value") is not None:
            return str(data.get("value"))
        value = record.get("value")
        if isinstance(value, dict):
            return str(value.get("value", ""))
        return str(value or "")

    def matches(record: dict) -> bool:
        return record.get("type") == "A" and record_value(record) == args.ip

    if not any(matches(record) for record in records):
        other_a = next((record for record in records if record.get("type") == "A"), None)
        if other_a and other_a.get("id") is not None:
            status, payload = call("PATCH", f"/api/v2/domains/{fqdn}/dns-records/{other_a['id']}",
                                   token, {"type": "A", "value": args.ip, "ttl": 600})
            report["steps"].append({"step": "обновить A-запись", "http": status, "id": other_a.get("id"), "response": payload})
        else:
            status, payload = call("POST", f"/api/v2/domains/{fqdn}/dns-records",
                                   token, {"type": "A", "value": args.ip})
            report["steps"].append({"step": "создать A-запись", "http": status, "response": payload})
        if status not in (200, 201, 204):
            report["error"] = payload
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 1
    else:
        report["steps"].append({"step": "A-запись уже совпадает", "http": 0, "skipped": True})

    status, payload = call("GET", f"/api/v2/domains/{fqdn}/dns-records", token)
    report["steps"].append({"step": "проверить чтением", "http": status})
    if status != 200:
        report["error"] = payload
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1
    final = payload.get("dns_records") or payload.get("records") or []
    report["records"] = [{"id": r.get("id"), "type": r.get("type"), "value": record_value(r),
                          "subdomain": (r.get("data") or {}).get("subdomain") if isinstance(r.get("data"), dict) else r.get("subdomain")}
                         for r in final]
    report["a_record_ok"] = any(matches(record) for record in final)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["a_record_ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
