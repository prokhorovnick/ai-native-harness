#!/usr/bin/env python3
"""Кейс 1: примитивное веб-приложение с бэкенд-сервисом.

GET /              — страница с кнопкой проверки бэкенда.
GET /api/health    — JSON: статус сервиса, хост, время.
Слушает 0.0.0.0:80 (порт по умолчанию), без внешних зависимостей.
"""
from __future__ import annotations

import json
import os
import socket
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = "0.0.0.0"
PORT = int(os.environ.get("AIDI_PORT", "80"))

PAGE = """<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Стенд aidi</title>
  <style>
    body { font-family: system-ui, sans-serif; max-width: 720px; margin: 3rem auto; padding: 0 1rem; background: #f5f7fb; color: #1b2430; }
    .card { background: #fff; border-radius: 12px; padding: 1.5rem; box-shadow: 0 4px 18px rgba(20,30,60,.08); }
    button { background: #2457d6; color: #fff; border: 0; border-radius: 8px; padding: .7rem 1.1rem; font-size: 1rem; cursor: pointer; }
    pre { background: #0f172a; color: #d7e3ff; padding: 1rem; border-radius: 8px; overflow: auto; }
  </style>
</head>
<body>
  <div class="card">
    <h1>Стенд aidi</h1>
    <p>Простое веб-приложение с бэкенд-сервисом. Нажмите кнопку, чтобы проверить ответ бэкенда.</p>
    <button id="check">Проверить бэкенд</button>
    <pre id="out">Нажмите «Проверить бэкенд».</pre>
  </div>
  <script>
    document.getElementById('check').addEventListener('click', async () => {
      const out = document.getElementById('out');
      out.textContent = 'Загрузка…';
      try {
        const r = await fetch('/api/health', {cache: 'no-store'});
        const data = await r.json();
        out.textContent = JSON.stringify(data, null, 2);
      } catch (e) {
        out.textContent = 'Ошибка: ' + e;
      }
    });
  </script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    server_version = "aidi-web/1.0"

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/":
            self._send(200, PAGE.encode("utf-8"), "text/html; charset=utf-8")
        elif path == "/api/health":
            payload = {
                "status": "ok",
                "service": "aidi-web",
                "host": socket.gethostname(),
                "time": datetime.now(timezone.utc).isoformat(),
            }
            self._send(200, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
        else:
            self._send(404, json.dumps({"error": "not found"}).encode("utf-8"), "application/json; charset=utf-8")

    def log_message(self, fmt: str, *args) -> None:
        print(f"{self.address_string()} - {fmt % args}", flush=True)


if __name__ == "__main__":
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
