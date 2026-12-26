#!/usr/bin/env python3
"""Локальный статус цепочки возобновления (driver_m31_resume.sh) для проверки без модели (wait.start)."""
import json
import os
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

LOG = Path("/tmp/opencode/runs/w7-driver.log")
STATE = Path("/tmp/opencode/w7/last-report")
PATTERNS = ("driver_m31_resume.sh", "driver_m31_fast.sh", "run_trigger_evals.py", "run_scenarios.py", "trigger_explicit.py", "topup_runs.py")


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
        current = text.rsplit("M31_RESUME_START", 1)[-1] if "M31_RESUME_START" in text else ""
        lines = [line for line in current.split("\n") if line.strip()]
        last = float(STATE.read_text()) if STATE.is_file() else 0.0
        tail = " | ".join(lines[-2:])[-300:]
        payload = {
            "done": "M31_RESUME_DONE" in current,
            "alive": alive(),
            "tail": tail,
            "changed_sets": count("/tmp/opencode/runs/w7-triggers-m31-final/sets"),
            "c01": count("/tmp/opencode/runs/w7-02-c01-m31"),
            "pm": count("/tmp/opencode/runs/w7-02-pm-m31"),
            "s01": count("/tmp/opencode/runs/w7-02-s01-m31"),
            "minutes_since_report": round((time.time() - last) / 60) if last else 999,
            "quota_waiting": "ограничение провайдера" in tail and "завершён" not in tail,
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
            self.send_response(204)
            self.end_headers()
            return
        self.send_error(404)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", 8765), Handler).serve_forever()
