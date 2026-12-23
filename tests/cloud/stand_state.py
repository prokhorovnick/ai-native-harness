#!/usr/bin/env python3
"""Состояние стендов CloudCore в репозитории: docs/processes/state/stands.json.

Читает только список серверов и связанные справочники; секреты не печатает.
Запуск: python3 tests/cloud/stand_state.py [--prefix aidi-]
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "infra" / "infra-cloudcore" / "scripts"))
import cc  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefix", default="aidi-")
    parser.add_argument("--out", type=Path, default=ROOT / "docs" / "processes" / "state" / "stands.json")
    args = parser.parse_args()
    client = cc.Client(cc.load_credentials(argparse.Namespace(secrets=None, password_file=None)))
    flavors = {item["id"]: item for item in client.flavors()}
    images = {item["id"]: item.get("name") for item in client.images()}
    stands = []
    for server in client.servers():
        if not server.get("name", "").startswith(args.prefix):
            continue
        flavor = flavors.get((server.get("flavor") or {}).get("id"), {})
        stands.append({
            "name": server["name"], "id": server["id"], "status": server.get("status"),
            "ipv4": cc.ipv4(server), "created": server.get("created"),
            "launched_at": server.get("OS-SRV-USG:launched_at"),
            "flavor": flavor.get("name"), "vcpus": flavor.get("vcpus"), "ram_mb": flavor.get("ram"),
            "disk_gb": flavor.get("disk"), "image": images.get((server.get("image") or {}).get("id")),
            "keypair": server.get("key_name"), "security_groups": [g.get("name") for g in server.get("security_groups") or []],
        })
    data = {"updated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "prefix": args.prefix, "stands": stands}
    try:
        previous = json.loads(args.out.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        previous = {}
    if previous.get("serverspace"):
        data["serverspace"] = previous["serverspace"]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"стендов: {len(stands)}; записано в {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
