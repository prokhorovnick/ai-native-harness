#!/usr/bin/env python3
"""Скачать образ Glance в файл потоком.

Запуск: python3 tests/cloud/glance_download.py <имя или id образа> <путь>
Токен CloudCore берётся из профиля; в вывод не печатается.
"""
from __future__ import annotations

import argparse
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "infra" / "infra-cloudcore" / "scripts"))
import cc  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", help="имя или id образа")
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    client = cc.Client(cc.load_credentials(argparse.Namespace(secrets=None, password_file=None)))
    client.authenticate()
    image = next((item for item in client.images()
                  if item.get("name") == args.image or item.get("id") == args.image), None)
    if image is None:
        print(f"образ «{args.image}» не найден", file=sys.stderr)
        return 1
    url = client.endpoint("image") + f"/v2/images/{image['id']}/file"
    request = urllib.request.Request(url, headers={"X-Auth-Token": client.token})
    args.out.parent.mkdir(parents=True, exist_ok=True)
    total = 0
    with urllib.request.urlopen(request, timeout=300) as response, args.out.open("wb") as target:
        while True:
            chunk = response.read(1 << 20)
            if not chunk:
                break
            target.write(chunk)
            total += len(chunk)
    print(f"скачано {total} байт в {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
