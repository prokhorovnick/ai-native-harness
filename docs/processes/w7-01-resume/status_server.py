#!/usr/bin/env python3
"""Локальный статус драйвера модельных прогонов для проверки без модели (wait.start)."""
import json
import os
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

LOG = Path("/tmp/opencode/runs/w7-driver.log")
STATE = Path("/tmp/opencode/w7/last-report")
DONE_FLAG = Path("/tmp/opencode/w7/done-wake-sent")
PATTERNS = ("driver_m31_all.sh", "driver_m31_root.sh", "driver_m31b.sh", "driver_m31_final.sh", "driver_m31.sh", "driver_final.sh", "driver_takeover.sh", "run_trigger_evals.py", "run_scenarios.py", "trigger_explicit.py", "topup_runs.py")
START = "драйвер-продолжение: старт"


def alive() -> bool:
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            cmd = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", "ignore")
        except OSError:
            continue
        if any(pattern in cmd for pattern in PATTERNS):
            return True
    return False


def count(path: str) -> int:
    directory = Path(path)
    return len(list(directory.glob("*.json"))) if directory.is_dir() else 0


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/status":
            self.send_error(404)
            return
        text = LOG.read_text(encoding="utf-8") if LOG.is_file() else ""
        lines = [line for line in text.split("\n") if line.strip()]
        last = float(STATE.read_text()) if STATE.is_file() else 0.0
        tail = " | ".join(lines[-2:])[-300:]
        payload = {
            "done": "M31_ALL_DONE" in text and not DONE_FLAG.is_file(),
            "alive": alive(),
            "tail": tail,
            "changed_sets": count("/tmp/opencode/runs/w7-triggers-m31-all/sets"),
            "unchanged_sets": count("/tmp/opencode/runs/w7-triggers-m31-all-r4/sets"),
            "minutes_since_report": round((time.time() - last) / 60) if last else 999,
            "quota_waiting": ("ограничение провайдера" in tail or "квота провайдера" in tail) and "завершён" not in tail,
        }
        body = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path.startswith("/wake"):
            STATE.write_text(str(time.time()))
            if "reason=done" in self.path:
                DONE_FLAG.write_text("1")
            self.send_response(204)
            self.end_headers()
            return
        self.send_error(404)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", 8765), Handler).serve_forever()
