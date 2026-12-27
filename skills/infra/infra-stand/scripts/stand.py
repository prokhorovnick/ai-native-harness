#!/usr/bin/env python3
"""Операции со стендами проекта через MCP-мосты: list, status, ensure, start, ready, run, upload,
download, screenshot, stop, verify.

Стенды берутся из профиля проекта (`.harness/project.json` → `environments` с `kind: stand`).
Мосты — `~/.local/share/manage-<ОС>/bridge/server.mjs`, конфигурация — `~/.config/manage-<ОС>/`
(пути можно переопределить переменными `STAND_BRIDGE_ROOT` и `STAND_CONFIG_ROOT`).
Операции `list` и `status` только читают состояние и не будят стенд.

Использование:
    python3 infra-stand/scripts/stand.py list [--root .]
    python3 infra-stand/scripts/stand.py status <стенд>
    python3 infra-stand/scripts/stand.py ensure|start|ready|stop|verify <стенд>
    python3 infra-stand/scripts/stand.py ready <стенд> [--wait <секунды>]
    python3 infra-stand/scripts/stand.py run <стенд> [--as-root] [--cmd "<команда>"] [-- <команда>]
    python3 infra-stand/scripts/stand.py upload <стенд> <локальный> <удалённый>
    python3 infra-stand/scripts/stand.py download <стенд> <удалённый> <локальный>
    python3 infra-stand/scripts/stand.py screenshot <стенд> --out <файл>
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import select
import subprocess
import sys
import time
from pathlib import Path

TOOLS = {
    "linux": {"status": "vm_status", "start": "vm_start", "stop": "vm_stop", "run": "run",
              "upload": "upload", "download": "download", "screenshot": "screenshot"},
    "macos": {"status": "vm_status", "start": "vm_start", "stop": "vm_stop", "run": "run",
              "upload": "upload", "download": "download", "screenshot": "screenshot"},
    # Мост Windows отдаёт имена без префикса: префикс `windows_` добавляет OpenCode для MCP-сервера.
    "windows": {"status": "vm_status", "start": "vm_start", "stop": "vm_stop",
                "run": "PowerShell", "screenshot": "Screenshot"},
}
HOSTNAME = {"linux": "hostname", "macos": "hostname", "windows": "$env:COMPUTERNAME"}
IDLE_CONFIG = {"linux": "cat /etc/manage-linux/idle-shutdown.json",
               "macos": "cat '/Library/Application Support/manage-macos/idle-shutdown.json'",
               "windows": "Get-Content C:\\ProgramData\\manage-windows\\idle-shutdown.json"}
READ_ONLY = {"list", "status"}


class BridgeError(RuntimeError):
    pass


class Bridge:
    """Клиент MCP-моста стенда поверх stdio: один процесс на операцию."""

    def __init__(self, platform: str, timeout: float):
        self.platform = platform
        self.timeout = timeout
        self.directory = Path(os.environ.get("STAND_BRIDGE_ROOT", Path.home() / ".local" / "share")) / f"manage-{platform}" / "bridge"
        self.config_dir = Path(os.environ.get("STAND_CONFIG_ROOT", Path.home() / ".config")) / f"manage-{platform}"
        self.proc: subprocess.Popen | None = None
        self._id = 0

    def available(self) -> bool:
        return (self.directory / "server.mjs").is_file()

    def __enter__(self) -> "Bridge":
        env = dict(os.environ)
        for name in ("MANAGE_LINUX_CONFIG_DIR", "MANAGE_MACOS_CONFIG_DIR", "MANAGE_WINDOWS_CONFIG_DIR"):
            env[name] = str(self.config_dir)
        self.proc = subprocess.Popen(["node", str(self.directory / "server.mjs")], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, text=True, env=env)
        self.request("initialize", {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "stand-cli", "version": "1"}})
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})
        return self

    def __exit__(self, *exc_info) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()

    def _send(self, message: dict) -> None:
        assert self.proc and self.proc.stdin
        self.proc.stdin.write(json.dumps(message) + "\n")
        self.proc.stdin.flush()

    def request(self, method: str, params: dict, timeout: float | None = None) -> dict:
        assert self.proc and self.proc.stdout
        self._id += 1
        expected = self._id
        self._send({"jsonrpc": "2.0", "id": expected, "method": method, "params": params})
        deadline = time.monotonic() + (timeout or self.timeout)
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise BridgeError(f"таймаут ответа моста на {method}")
            ready, _, _ = select.select([self.proc.stdout], [], [], remaining)
            if not ready:
                continue
            line = self.proc.stdout.readline()
            if not line:
                raise BridgeError("мост закрыл соединение")
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                continue
            if message.get("id") != expected:
                continue
            if "error" in message:
                raise BridgeError(str(message["error"].get("message", message["error"]))[:300])
            return message.get("result", {})

    def call(self, tool: str, arguments: dict) -> dict:
        result = self.request("tools/call", {"name": tool, "arguments": arguments})
        content = result.get("content", [])
        text = next((item.get("text", "") for item in content if item.get("type") == "text"), "")
        try:
            data = json.loads(text)
        except (json.JSONDecodeError, TypeError):
            data = text
        images = [{"data": item.get("data", ""), "mime": item.get("mimeType", "")} for item in content if item.get("type") == "image"]
        return {"ok": not result.get("isError"), "tool": tool, "data": data, "images": images}


def load_profile(root: Path) -> dict:
    try:
        data = json.loads((root / ".harness" / "project.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise SystemExit(f"профиль проекта недоступен: {error}")
    return data if isinstance(data, dict) else {}


def stands(profile: dict, root: Path) -> list[dict]:
    result = []
    for env_id in profile.get("environments", []) or []:
        path = root / ".harness" / "environments" / f"{env_id}.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(data, dict) and data.get("kind") == "stand":
            result.append({"id": env_id, "platform": data.get("platform"), "host": data.get("host"), "path": path})
    return result


def is_active(data: object) -> bool:
    return isinstance(data, dict) and (data.get("status") == "ACTIVE" or data.get("active") is True)


def stdout_of(result: dict) -> str:
    """Вывод команды. Windows-MCP оборачивает его: «Response: <вывод>\n\nStatus Code: N»."""
    data = result.get("data")
    if isinstance(data, dict):
        return str(data.get("stdout", "")).strip()
    text = str(data).strip()
    if text.startswith("Response:"):
        text = text[len("Response:"):].strip()
        index = text.rfind("Status Code:")
        if index > 0:
            text = text[:index].strip()
    return text


def stderr_of(result: dict) -> str:
    """Ошибка канала: при недоступном SSH именно она объясняет, почему готовность не заявлена."""
    data = result.get("data")
    return str(data.get("stderr", "")).strip() if isinstance(data, dict) else ""


def run_tool(bridge: Bridge, tools: dict, command: str, as_root: bool = False) -> dict:
    if bridge.platform == "windows":
        result = bridge.call(tools["run"], {"command": command})
        text = str(result.get("data") or "")
        tail = text.rsplit("Status Code:", 1)[1].strip() if "Status Code:" in text else "0"
        return {**result, "data": {"stdout": stdout_of(result), "stderr": "", "exit_code": int(tail) if tail.isdigit() else 0}}
    return bridge.call(tools["run"], {"command": command, "as_root": as_root, "keepalive": True})


def wait_ready(bridge: Bridge, tools: dict, platform: str, wait: float) -> tuple[dict, int]:
    """Проверка готовности канала с повтором до истечения ожидания.

    Включённая машина не означает готовность: канал может отвечать не сразу. Нулевое ожидание — одна
    проверка, как раньше.
    """
    command = "true" if platform != "windows" else "Write-Output ready"
    deadline = time.monotonic() + max(wait, 0.0)
    attempts = 0
    while True:
        attempts += 1
        probe = run_tool(bridge, tools, command)
        remaining = deadline - time.monotonic()
        if probe["ok"] or remaining <= 0:
            return probe, attempts
        time.sleep(min(2.0, max(0.1, remaining)))


def take_screenshot(bridge: Bridge, tools: dict, platform: str, out: str | None) -> tuple[dict, Path, int]:
    """Снимок экрана стенда. Windows-MCP возвращает изображение в ответе, файл на машине агента не создаётся."""
    if platform == "windows":
        result = bridge.call(tools["screenshot"], {})
        path = Path(out or "/tmp/stand-screen.png")
        image = next(iter(result.get("images") or []), None)
        if result["ok"] and image and image.get("data"):
            path.write_bytes(base64.b64decode(image["data"]))
        return result, path, (path.stat().st_size if path.is_file() else 0)
    result = bridge.call(tools["screenshot"], {"path": out, "format": "jpeg", "max_width": 1280})
    path = Path(out or "/tmp/stand-verify.jpg")
    return result, path, (path.stat().st_size if path.is_file() else 0)


def emit(payload: dict) -> int:
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if payload.get("ok") else 1


def operate(stand: dict, operation: str, args) -> dict:
    platform = stand["platform"]
    tools = TOOLS.get(platform)
    if not tools:
        return {"ok": False, "stand": stand["id"], "error": f"платформа «{platform}» не поддержана"}
    bridge = Bridge(platform, args.timeout)
    if not bridge.available():
        return {"ok": False, "stand": stand["id"], "error": f"мост не найден: {bridge.directory}"}
    try:
        with bridge:
            if operation == "status":
                result = bridge.call(tools["status"], {})
                return {"ok": result["ok"], "stand": stand["id"], "operation": operation, "result": result["data"]}
            if operation == "ensure":
                state = bridge.call(tools["status"], {})
                if not state["ok"]:
                    # Состояние не получено: запуск вслепую может разбудить не тот ресурс или повторить уже сделанное.
                    return {"ok": False, "stand": stand["id"], "operation": operation,
                            "error": "состояние стенда не получено: запуск не выполнялся", "result": state["data"]}
                if is_active(state["data"]):
                    return {"ok": True, "stand": stand["id"], "operation": operation, "noop": True, "result": state["data"]}
                started = bridge.call(tools["start"], {})
                return {"ok": started["ok"], "stand": stand["id"], "operation": operation, "noop": False, "result": started["data"]}
            if operation in ("start", "stop"):
                result = bridge.call(tools[operation], {})
                return {"ok": result["ok"], "stand": stand["id"], "operation": operation, "result": result["data"]}
            if operation == "ready":
                state = bridge.call(tools["status"], {})
                if not state["ok"]:
                    return {"ok": False, "stand": stand["id"], "operation": operation,
                            "error": "состояние стенда не получено: запуск не выполнялся", "result": state["data"]}
                if is_active(state["data"]):
                    started = {"ok": True, "data": state["data"], "noop": True}
                else:
                    started = bridge.call(tools["start"], {})
                if not started["ok"]:
                    return {"ok": False, "stand": stand["id"], "operation": operation, "started": started["data"],
                            "error": "стенд не запущен"}
                probe, attempts = wait_ready(bridge, tools, platform, args.wait)
                return {"ok": probe["ok"], "stand": stand["id"], "operation": operation, "noop": started.get("noop", False),
                        "started": started["data"], "probe": probe["data"], "attempts": attempts}
            if operation == "run":
                result = run_tool(bridge, tools, args.cmd or " ".join(args.command), args.as_root)
                return {"ok": result["ok"], "stand": stand["id"], "operation": operation, "result": result["data"]}
            if operation in ("upload", "download"):
                if operation not in tools:
                    return {"ok": False, "stand": stand["id"], "operation": operation,
                            "error": "передача файлов через мост Windows не поддержана: использовать scp по SSH"}
                arguments = ({"local_path": args.paths[0], "remote_path": args.paths[1]} if operation == "upload"
                             else {"remote_path": args.paths[0], "local_path": args.paths[1]})
                result = bridge.call(tools[operation], arguments)
                return {"ok": result["ok"], "stand": stand["id"], "operation": operation, "result": result["data"]}
            if operation == "screenshot":
                result, path, size = take_screenshot(bridge, tools, platform, args.out)
                return {"ok": result["ok"] and size > 0, "stand": stand["id"], "operation": operation, "path": str(path), "bytes": size}
            state = bridge.call(tools["status"], {})
            checks = [{"name": "active", "ok": is_active(state["data"])}]
            if checks[0]["ok"]:
                host = run_tool(bridge, tools, HOSTNAME[platform], as_root=False)
                checks.append({"name": "identity", "ok": host["ok"] and stdout_of(host).lower() == str(stand.get("host", "")).lower(),
                               "detail": stdout_of(host) or stderr_of(host)[:200]})
                idle = run_tool(bridge, tools, IDLE_CONFIG[platform], as_root=True)
                try:
                    idle_minutes = json.loads(stdout_of(idle)).get("idle_minutes")
                except json.JSONDecodeError:
                    idle_minutes = None
                checks.append({"name": "idle-shutdown", "ok": idle_minutes == 30, "detail": f"idle_minutes={idle_minutes}"})
                result, path, size = take_screenshot(bridge, tools, platform, args.out or "/tmp/stand-verify.jpg")
                checks.append({"name": "screen", "ok": result["ok"] and size > 0})
            return {"ok": all(item["ok"] for item in checks), "stand": stand["id"], "operation": "verify", "checks": checks}
    except (BridgeError, OSError, subprocess.SubprocessError) as error:
        return {"ok": False, "stand": stand["id"], "operation": operation, "error": str(error)[:300]}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("operation", choices=("list", "status", "ensure", "start", "ready", "run", "upload", "download", "screenshot", "stop", "verify"))
    parser.add_argument("stand", nargs="?")
    parser.add_argument("paths", nargs="*")
    parser.add_argument("--root", default=".")
    parser.add_argument("--timeout", type=float, default=600.0)
    parser.add_argument("--wait", type=float, default=0.0,
                        help="секунды ожидания готовности канала после запуска; 0 — одна проверка")
    parser.add_argument("--as-root", action="store_true")
    parser.add_argument("--out")
    parser.add_argument("--cmd", help="команда одной строкой (вместо аргументов после --)")
    args = parser.parse_args()
    args.command = list(args.paths) if args.operation == "run" else []
    root = Path(args.root).resolve()
    profile = load_profile(root)
    if args.operation == "list":
        items = []
        for stand in stands(profile, root):
            if args.stand and stand["id"] != args.stand:
                continue
            items.append(operate(stand, "status", args))
        return emit({"ok": all(item["ok"] for item in items), "operation": "list", "stands": items})
    known = {item["id"]: item for item in stands(profile, root)}
    stand = known.get(args.stand or "")
    if not stand:
        return emit({"ok": False, "error": f"стенд «{args.stand}» не найден в профиле проекта", "known": sorted(known)})
    if args.operation in ("upload", "download") and len(args.paths) != 2:
        return emit({"ok": False, "error": "нужны два пути: локальный и удалённый"})
    if args.operation == "run" and not args.command and not args.cmd:
        return emit({"ok": False, "error": "нужна команда: укажите её после --"})
    return emit(operate(stand, args.operation, args))


if __name__ == "__main__":
    raise SystemExit(main())
