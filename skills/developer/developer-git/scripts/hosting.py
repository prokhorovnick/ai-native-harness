#!/usr/bin/env python3
"""Запрос к API хостинга репозитория (Gitea) из окружения с ключом.

Скрипт вызывается только через механизм секретов: значение ключа лежит в переменной окружения, имя которой
передано `--token-env`, и не попадает в аргументы. Ответ печатается в stdout как JSON: `status` и `json`.

Использование:
    python3 hosting.py request --api-base https://<хост>/api/v1/repos/<владелец>/<репозиторий> \
        --method GET --path /pulls --token-env GIT_TOKEN [--body-file <файл>] [--expect 200,201]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
HOST_RE = re.compile(r"^[A-Za-z0-9.-]+(?::\d+)?$")
ENV_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
PATH_RE = re.compile(r"^/[A-Za-z0-9._~!$&'()*+,;=:@%/?&-]*$")
API_BASE_RE = re.compile(r"^https?://[A-Za-z0-9.-]+(?::\d+)?/api/v1/repos/[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")
METHODS = ("GET", "POST", "PATCH", "PUT", "DELETE")


def parse_remote(url: str) -> dict | None:
    """Адрес API Gitea по адресу remote: https://host/owner/repo[.git] или git@host:owner/repo[.git]."""
    text = url.strip()
    match = re.match(r"^(https?)://(?:[^@/]+@)?([^/:]+(?::\d+)?)/([^/]+)/([^/]+?)(?:\.git)?/?$", text)
    if match:
        scheme, host, owner, repo = match.group(1), match.group(2), match.group(3), match.group(4)
    else:
        match = re.match(r"^(?:ssh://)?(?:[^@/]+@)?([^/:]+(?::\d+)?)[:/]([^/]+)/([^/]+?)(?:\.git)?/?$", text)
        if not match:
            return None
        scheme, host, owner, repo = "https", match.group(1), match.group(2), match.group(3)
    if not HOST_RE.fullmatch(host) or not NAME_RE.fullmatch(owner) or not NAME_RE.fullmatch(repo):
        return None
    base = f"{scheme}://{host}"
    return {"scheme": scheme, "host": host, "owner": owner, "repo": repo,
            "api": f"{base}/api/v1/repos/{owner}/{repo}", "web": f"{base}/{owner}/{repo}"}


def request(method: str, url: str, token: str, body: dict | None, timeout: float = 30.0) -> tuple[int, object, str]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", f"token {token}")
    req.add_header("Accept", "application/json")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
            status = response.status
    except urllib.error.HTTPError as error:
        raw = error.read().decode("utf-8", errors="replace")
        status = error.code
    except (urllib.error.URLError, OSError) as error:
        return 0, None, str(error)
    try:
        parsed = json.loads(raw) if raw.strip() else None
    except json.JSONDecodeError:
        parsed = None
    return status, parsed, raw


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("request",))
    parser.add_argument("--api-base", required=True)
    parser.add_argument("--method", required=True, choices=METHODS)
    parser.add_argument("--path", required=True)
    parser.add_argument("--token-env", required=True)
    parser.add_argument("--body-file", default=None)
    parser.add_argument("--expect", default="200")
    parser.add_argument("--timeout", type=float, default=30.0)
    args = parser.parse_args()
    if not API_BASE_RE.fullmatch(args.api_base):
        parser.error("--api-base: ожидается адрес вида https://<хост>/api/v1/repos/<владелец>/<репозиторий>")
    if not PATH_RE.fullmatch(args.path) or ".." in args.path:
        parser.error("--path: недопустимый путь API")
    if not ENV_RE.fullmatch(args.token_env):
        parser.error("--token-env: недопустимое имя переменной")
    token = os.environ.get(args.token_env, "")
    if not token:
        print(json.dumps({"status": 0, "json": None, "error": f"в окружении нет {args.token_env}"}), flush=True)
        return 3
    body = None
    if args.body_file:
        try:
            body = json.loads(Path(args.body_file).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            parser.error(f"--body-file: {error}")
    status, parsed, raw = request(args.method, args.api_base + args.path, token, body, args.timeout)
    payload = {"status": status, "json": parsed}
    if status == 0:
        payload["error"] = raw
    elif parsed is None and raw.strip():
        payload["text"] = raw[:2000]
    print(json.dumps(payload, ensure_ascii=False), flush=True)
    try:
        expected = {int(item) for item in args.expect.split(",") if item.strip()}
    except ValueError:
        parser.error("--expect: список кодов через запятую")
    return 0 if status in expected else 1


if __name__ == "__main__":
    raise SystemExit(main())
