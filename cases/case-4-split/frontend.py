#!/usr/bin/env python3
"""Кейс 4: фронтенд после разделения aidi-web на два микросервиса."""
from __future__ import annotations

import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("AIDI_PORT", "8081"))
PAGE = """<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Стенд aidi</title>
<style>body{font-family:system-ui,sans-serif;max-width:720px;margin:3rem auto;padding:0 1rem;background:#f5f7fb;color:#1b2430}.card{background:#fff;border-radius:12px;padding:1.5rem;box-shadow:0 4px 18px rgba(20,30,60,.08)}button{background:#2457d6;color:#fff;border:0;border-radius:8px;padding:.7rem 1.1rem;font-size:1rem;cursor:pointer}pre{background:#0f172a;color:#d7e3ff;padding:1rem;border-radius:8px;overflow:auto}</style></head>
<body><div class="card"><h1>Стенд aidi</h1><p>Фронтенд после разделения сервиса. Бэкенд здоровья — отдельный микросервис.</p>
<button id="check">Проверить бэкенд</button><pre id="out">Нажмите «Проверить бэкенд».</pre></div>
<script>document.getElementById('check').addEventListener('click',async()=>{const out=document.getElementById('out');out.textContent='Загрузка…';try{const r=await fetch('/api/health',{cache:'no-store'});out.textContent=JSON.stringify(await r.json(),null,2)}catch(e){out.textContent='Ошибка: '+e}});</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        if self.path in ("/", "/index.html"):
            body = PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            body = b'{"error":"not found"}'
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    def log_message(self, fmt: str, *args) -> None:
        print(f"frontend: {fmt % args}", flush=True)


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
