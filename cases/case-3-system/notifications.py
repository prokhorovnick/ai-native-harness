#!/usr/bin/env python3
"""Кейс 3: бэкенд уведомлений. Читает доменные события из Redis Streams и хранит проекцию."""
from __future__ import annotations

import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import redis

PORT = int(os.environ.get("NOTIFY_PORT", "8002"))
STREAM = os.environ.get("ORDERS_STREAM", "aidi.orders")
r = redis.Redis(host="127.0.0.1", port=6379, decode_responses=True)
notifications: list[dict] = []
lock = threading.Lock()


def consume() -> None:
    last_id = "0-0"
    while True:
        try:
            items = r.xread({STREAM: last_id}, count=10, block=1000)
            for _stream, entries in items or []:
                for entry_id, fields in entries:
                    last_id = entry_id
                    try:
                        order = json.loads(fields.get("order", "{}"))
                    except json.JSONDecodeError:
                        order = {}
                    with lock:
                        notifications.append({"event": fields.get("event"), "order": order, "at": fields.get("at"), "stream_id": entry_id})
        except Exception as error:  # noqa: BLE001
            print(f"notifications consumer: {error}", flush=True)
            time.sleep(1)


class Handler(BaseHTTPRequestHandler):
    def _json(self, status: int, payload) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        if self.path.startswith("/notifications"):
            with lock:
                self._json(200, notifications)
        else:
            self._json(404, {"error": "not found"})

    def log_message(self, fmt: str, *args) -> None:
        print(f"notifications: {fmt % args}", flush=True)


if __name__ == "__main__":
    threading.Thread(target=consume, daemon=True).start()
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
