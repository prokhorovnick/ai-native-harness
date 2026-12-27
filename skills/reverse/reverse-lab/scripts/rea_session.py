#!/usr/bin/env python3
"""Сессия REA через MCP-сервер: проверка схем, таймауты, экспорт доказательств, закрытие цели.

Сценарий задаётся планом в JSON:

    {"open": {"path": "<каталог исследования>/app.exe", "provider_id": "ghidra"},
     "steps": [{"tool": "binary_overview", "args": {}, "timeout": 900},
               {"tool": "search_strings", "args": {"pattern": "goloom"}}],
     "export": "<каталог исследования>/evidence/session.json",
     "close": true}

Конфигурация сервера — вывод `lab.py mcp-config` (файл с `mcp.servers.<имя>`) или
объект сервера с полем `command`. Аргументы каждого вызова сверяются со схемой
инструмента из `tools/list`: отсутствующее обязательное поле и неизвестный параметр —
ошибка до отправки вызова. Цель закрывается в любом исходе.

Использование:
    python3 scripts/rea_session.py --server <конфигурация> --plan <план.json> --out <каталог> [--server-name rea-<id>]

Код возврата: 0 — все шаги выполнены; 1 — ошибка запуска или плана; 3 — шаг вернул ошибку.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path


class SessionError(RuntimeError):
    pass


def load_server(path: Path, name: str | None) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if "command" in data:
        return data
    servers = data.get("mcp", {}).get("servers", {})
    if not servers:
        raise SessionError("в конфигурации нет серверов")
    key = name or next(iter(servers))
    if key not in servers:
        raise SessionError(f"сервер {key} не найден")
    return servers[key]


class Client:
    """Минимальный клиент MCP поверх stdio."""

    def __init__(self, command: list[str]) -> None:
        self.process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1)
        self.counter = 0

    def request(self, method: str, params: dict, timeout: float) -> dict:
        self.counter += 1
        ident = self.counter
        message = {"jsonrpc": "2.0", "id": ident, "method": method, "params": params}
        assert self.process.stdin and self.process.stdout
        try:
            self.process.stdin.write(json.dumps(message) + "\n")
            self.process.stdin.flush()
        except (BrokenPipeError, OSError) as error:
            raise SessionError(f"сервер недоступен: {error}") from error
        deadline = time.time() + timeout
        while time.time() < deadline:
            line = self.process.stdout.readline()
            if not line:
                raise SessionError("сервер закрыл соединение")
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                answer = json.loads(line)
            except ValueError:
                continue
            if answer.get("id") != ident:
                continue
            if "error" in answer:
                raise SessionError(f"{method}: {json.dumps(answer['error'], ensure_ascii=False)[:300]}")
            return answer.get("result", {})
        raise SessionError(f"{method}: превышен таймаут {timeout:.0f} с")

    def notify(self, method: str, params: dict) -> None:
        assert self.process.stdin
        self.process.stdin.write(json.dumps({"jsonrpc": "2.0", "method": method, "params": params}) + "\n")
        self.process.stdin.flush()

    def call(self, name: str, args: dict, timeout: float) -> str:
        result = self.request("tools/call", {"name": name, "arguments": args}, timeout)
        return "".join(item.get("text", "") for item in result.get("content", []) if item.get("type") == "text")

    def close(self) -> None:
        try:
            if self.process.stdin:
                self.process.stdin.close()
            self.process.wait(timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            self.process.kill()


def check_args(name: str, args: dict, schema: dict) -> None:
    missing = [key for key in schema.get("required", []) if key not in args]
    if missing:
        raise SessionError(f"{name}: нет обязательных параметров: {', '.join(missing)}")
    properties = schema.get("properties")
    if isinstance(properties, dict):
        unknown = [key for key in args if key not in properties]
        if unknown:
            raise SessionError(f"{name}: неизвестные параметры: {', '.join(unknown)}; допустимы: {', '.join(sorted(properties))}")


def run(server: dict, plan: dict, out: Path) -> tuple[int, list[str]]:
    out.mkdir(parents=True, exist_ok=True)
    log: list[str] = []
    client = Client(server["command"])
    failed = False
    try:
        client.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "rea-session", "version": "0.1"}}, 60)
        client.notify("notifications/initialized", {})
        tools = {item["name"]: item.get("inputSchema", {}) for item in client.request("tools/list", {}, 120).get("tools", [])}
        log.append(f"инструментов: {len(tools)}")
        steps: list[dict] = []
        if plan.get("open"):
            steps.append({"tool": "open_binary", "args": plan["open"], "timeout": plan.get("open_timeout", 3600)})
        steps += plan.get("steps", [])
        for number, step in enumerate(steps, start=1):
            name, args = step["tool"], step.get("args", {})
            if name not in tools:
                raise SessionError(f"инструмент {name} не найден")
            check_args(name, args, tools[name])
            text = client.call(name, args, float(step.get("timeout", 600)))
            (out / f"{number:02d}-{name}.json").write_text(text, encoding="utf-8")
            failed = failed or '"error"' in text[:200]
            log.append(f"{number:02d} {name}: {len(text)} симв.")
        if plan.get("export"):
            check_args("export_evidence_bundle", {"path": plan["export"]}, tools.get("export_evidence_bundle", {}))
            text = client.call("export_evidence_bundle", {"path": plan["export"]}, 900)
            (out / "export.json").write_text(text, encoding="utf-8")
            log.append("бандл доказательств экспортирован")
    except SessionError as error:
        log.append(f"ошибка: {error}")
        failed = True
    finally:
        if plan.get("close", True):
            try:
                client.call("close_binary", {}, 1800)
                log.append("цель закрыта")
            except SessionError as error:
                log.append(f"закрытие цели: {error}")
                failed = True
        client.close()
    (out / "session.log").write_text("\n".join(log) + "\n", encoding="utf-8")
    return (3 if failed else 0), log


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--server", type=Path, required=True)
    parser.add_argument("--server-name")
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        server = load_server(args.server, args.server_name)
        plan = json.loads(args.plan.read_text(encoding="utf-8"))
    except (OSError, ValueError, SessionError) as error:
        print(f"ошибка: {error}", file=sys.stderr)
        return 1
    code, log = run(server, plan, args.out)
    print("\n".join(log))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
