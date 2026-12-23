#!/usr/bin/env python3
"""Загрузить файл образа в Glance (приватный образ) с свойствами.

Запуск:
    python3 tests/cloud/glance_upload.py <файл> <имя> <формат> [ключ=значение ...] [--replace]
Пример:
    python3 tests/cloud/glance_upload.py pe-aidi.qcow2 win11-iot-ltsc-2024-pe-aidi qcow2 \
        os_type=windows hw_firmware_type=bios hw_vif_model=e1000e architecture=x86_64 --replace

Токен CloudCore берётся из профиля; в вывод не печатается. Файл отправляется потоком
с явным Content-Length (большие образы не читаются в память).
"""
from __future__ import annotations

import argparse
import http.client
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "infra" / "infra-cloudcore" / "scripts"))
import cc  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("file", type=Path)
    parser.add_argument("name")
    parser.add_argument("disk_format")
    parser.add_argument("props", nargs="*", help="свойства образа в виде ключ=значение")
    parser.add_argument("--replace", action="store_true", help="удалить образы с тем же именем")
    args = parser.parse_args()

    client = cc.Client(cc.load_credentials(argparse.Namespace(secrets=None, password_file=None)))
    client.authenticate()
    base = client.endpoint("image")
    token = {"X-Auth-Token": client.token}

    same = [item for item in client.images() if item.get("name") == args.name]
    if same and not args.replace:
        print(f"образ уже есть: {same[0]['id']} {same[0].get('status')}")
        return 0
    for item in same:
        request = urllib.request.Request(f"{base}/v2/images/{item['id']}", method="DELETE", headers=token)
        urllib.request.urlopen(request, timeout=120).read()
        print(f"удалён прежний образ {item['id']} ({item.get('status')})")

    body = {"name": args.name, "disk_format": args.disk_format, "container_format": "bare", "visibility": "private"}
    for prop in args.props:
        key, _, value = prop.partition("=")
        body[key] = value
    request = urllib.request.Request(f"{base}/v2/images", data=json.dumps(body).encode(), method="POST",
                                     headers={**token, "Content-Type": "application/json"})
    image = json.loads(urllib.request.urlopen(request, timeout=120).read().decode())
    image_id = image["id"]

    parsed = urllib.parse.urlsplit(f"{base}/v2/images/{image_id}/file")
    connection = http.client.HTTPSConnection(parsed.hostname, parsed.port or 443, timeout=1800)
    size = args.file.stat().st_size
    started = time.time()
    connection.putrequest("PUT", parsed.path)
    connection.putheader("X-Auth-Token", client.token)
    connection.putheader("Content-Type", "application/octet-stream")
    connection.putheader("Content-Length", str(size))
    connection.endheaders()
    sent = 0
    with args.file.open("rb") as stream:
        while True:
            chunk = stream.read(1 << 20)
            if not chunk:
                break
            connection.send(chunk)
            sent += len(chunk)
    response = connection.getresponse()
    response.read()
    connection.close()
    print(f"отправлено {sent} байт за {time.time() - started:.0f} с, ответ {response.status}")

    for _ in range(60):
        request = urllib.request.Request(f"{base}/v2/images/{image_id}", headers=token)
        status = json.loads(urllib.request.urlopen(request, timeout=60).read().decode()).get("status")
        if status in ("active", "killed", "deleted"):
            break
        time.sleep(5)
    print(f"образ {args.name}: id {image_id}, статус {status}")
    return 0 if status == "active" else 1


if __name__ == "__main__":
    raise SystemExit(main())
