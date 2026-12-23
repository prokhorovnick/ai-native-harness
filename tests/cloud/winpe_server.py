#!/usr/bin/env python3
"""Временный HTTP-сервер установки Windows для PE-образа.

WinPE (run.cmd) обращается к нему: `/ping`, `/step?name=…`, `/install.wim`,
`/Specialize.xml`, `/done`, `/failed` — чтение; `/log`, `/dp`, `/finallog`,
`/faillog` — запись журналов. Всё, что пришло, складывается в каталог журналов.

Запуск на сборщике:
    python3 winpe_server.py --root /root/wim --logs /root/winpe-logs --port 8000
"""
from __future__ import annotations

import argparse
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse


class Handler(BaseHTTPRequestHandler):
    root: Path
    logs: Path

    def _send(self, code: int, body: bytes = b"") -> None:
        self.send_response(code)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _record(self, message: str) -> None:
        with (self.logs / "events.log").open("a", encoding="utf-8") as stream:
            stream.write(f"{time.strftime('%H:%M:%S')} {message}\n")

    def do_GET(self) -> None:  # noqa: N802 — имя метода задано стандартом
        url = urlparse(self.path)
        if url.path == "/ping":
            self._send(200, b"ok")
            return
        if url.path == "/step":
            name = (parse_qs(url.query).get("name") or ["?"])[0]
            self._record(f"step {name}")
            self._send(200, b"ok")
            return
        if url.path in ("/done", "/failed"):
            self._record(url.path.strip("/"))
            self._send(200, b"ok")
            return
        if url.path in ("/install.wim", "/Specialize.xml"):
            target = self.root / url.path.lstrip("/")
            if not target.is_file():
                self._send(404, b"not found")
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(target.stat().st_size))
            self.end_headers()
            with target.open("rb") as stream:
                while True:
                    chunk = stream.read(1 << 20)
                    if not chunk:
                        break
                    try:
                        self.wfile.write(chunk)
                    except (BrokenPipeError, ConnectionResetError):
                        break
            return
        self._send(404, b"not found")

    def do_POST(self) -> None:  # noqa: N802 — имя метода задано стандартом
        url = urlparse(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        name = url.path.strip("/") or "post"
        (self.logs / f"{name}.log").write_bytes(body)
        self._record(f"post {name}: {length} байт")
        self._send(200, b"ok")

    def log_message(self, *args) -> None:  # noqa: D102 — журнал ведётся в events.log
        return


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, required=True, help="каталог с install.wim и Specialize.xml")
    parser.add_argument("--logs", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    args.logs.mkdir(parents=True, exist_ok=True)
    Handler.root = args.root
    Handler.logs = args.logs
    server = ThreadingHTTPServer(("0.0.0.0", args.port), Handler)
    print(f"сервер установки на 0.0.0.0:{args.port}, каталог {args.root}", flush=True)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
