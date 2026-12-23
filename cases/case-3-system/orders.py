#!/usr/bin/env python3
"""Кейс 3: бэкенд заказов. Создаёт заказ и публикует доменное событие в Redis Streams."""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import redis

PORT = int(os.environ.get("ORDERS_PORT", "8001"))
STREAM = os.environ.get("ORDERS_STREAM", "aidi.orders")
r = redis.Redis(host="127.0.0.1", port=6379, decode_responses=True)
orders: list[dict] = []


class Handler(BaseHTTPRequestHandler):
    def _json(self, status: int, payload) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        if self.path.startswith("/orders"):
            cached = r.get("aidi.orders.cache")
            if cached is not None:
                self.send_response(200)
                body = cached.encode("utf-8")
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("X-Cache", "HIT")
                self.end_headers()
                self.wfile.write(body)
                return
            payload = json.dumps(orders, ensure_ascii=False).encode("utf-8")
            r.setex("aidi.orders.cache", 30, payload.decode("utf-8"))
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("X-Cache", "MISS")
            self.end_headers()
            self.wfile.write(payload)
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/orders":
            self._json(404, {"error": "not found"})
            return
        length = int(self.headers.get("Content-Length") or 0)
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self._json(400, {"error": "invalid json"})
            return
        item = str(data.get("item") or "").strip()
        if not item:
            self._json(400, {"error": "item is required"})
            return
        order = {"id": len(orders) + 1, "item": item, "created": datetime.now(timezone.utc).isoformat()}
        orders.append(order)
        r.delete("aidi.orders.cache")
        r.xadd(STREAM, {"event": "order.created", "order": json.dumps(order, ensure_ascii=False), "at": order["created"]})
        self._json(201, order)

    def log_message(self, fmt: str, *args) -> None:
        print(f"orders: {fmt % args}", flush=True)


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
