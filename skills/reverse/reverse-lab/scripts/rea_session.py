#!/usr/bin/env python3
"""Сессия REA через MCP-сервер: проверка схем, таймауты, экспорт доказательств, закрытие цели.

Сценарий задаётся планом в JSON:

    {"open": {"path": "<каталог исследования>/app.exe", "provider_id": "ghidra"},
     "open_timeout": 3600,
     "steps": [{"tool": "binary_overview", "args": {}, "timeout": 900},
               {"tool": "search_strings", "args": {"pattern": "goloom"}}],
     "export": "<каталог исследования>/evidence/session.json",
     "close": true}

Конфигурация сервера — вывод `lab.py mcp-config` (файл с `mcp.servers.<имя>`) или
объект сервера с полем `command`. Аргументы каждого вызова сверяются со схемой
инструмента из `tools/list`: отсутствующее обязательное поле и неизвестный параметр —
ошибка до отправки вызова.

Правила:
- чтение ответа ограничено монотонным таймером, молчащий процесс не блокирует сессию;
- ответ проверяется на соответствие JSON-RPC 2.0, пустой ответ и `isError` считаются ошибкой;
- шаг с ошибкой останавливает сценарий; экспорт и закрытие выполняются в любом исходе;
- чужая цель не закрывается: закрытие выполняется, только если цель открыта этим запуском
  или `close` явно установлено в `true`;
- состояние запуска пишется в `<out>/state.json`; при повторном запуске уже открытая цель
  не открывается повторно.

Использование:
    python3 scripts/rea_session.py --server <конфигурация> --plan <план.json> --out <каталог> [--server-name rea-<id>]

Код возврата: 0 — все шаги выполнены; 1 — ошибка запуска или плана; 3 — шаг вернул ошибку.
"""
from __future__ import annotations

import argparse
import json
import queue
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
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
    """Клиент MCP поверх stdio с ограниченным ожиданием ответа."""

    def __init__(self, command: list[str]) -> None:
        self.process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1)
        self.lines: queue.Queue[str | None] = queue.Queue()
        self.counter = 0
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self) -> None:
        assert self.process.stdout
        for line in self.process.stdout:
            self.lines.put(line)
        self.lines.put(None)

    def request(self, method: str, params: dict, timeout: float) -> dict:
        self.counter += 1
        ident = self.counter
        assert self.process.stdin
        try:
            self.process.stdin.write(json.dumps({"jsonrpc": "2.0", "id": ident, "method": method, "params": params}) + "\n")
            self.process.stdin.flush()
        except (BrokenPipeError, OSError) as error:
            raise SessionError(f"сервер недоступен: {error}") from error
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise SessionError(f"{method}: превышен таймаут {timeout:g} с")
            try:
                line = self.lines.get(timeout=remaining)
            except queue.Empty:
                raise SessionError(f"{method}: превышен таймаут {timeout:g} с") from None
            if line is None:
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
            if answer.get("jsonrpc") != "2.0":
                raise SessionError(f"{method}: ответ не соответствует JSON-RPC 2.0")
            if "error" in answer:
                raise SessionError(f"{method}: {json.dumps(answer['error'], ensure_ascii=False)[:300]}")
            if "result" not in answer:
                raise SessionError(f"{method}: в ответе нет result")
            return answer["result"]

    def notify(self, method: str, params: dict) -> None:
        assert self.process.stdin
        try:
            self.process.stdin.write(json.dumps({"jsonrpc": "2.0", "method": method, "params": params}) + "\n")
            self.process.stdin.flush()
        except (BrokenPipeError, OSError):
            pass

    def call(self, name: str, args: dict, timeout: float) -> str:
        result = self.request("tools/call", {"name": name, "arguments": args}, timeout)
        text = "".join(item.get("text", "") for item in result.get("content", []) if item.get("type") == "text")
        if result.get("isError"):
            raise SessionError(f"{name}: инструмент вернул ошибку: {text[:200] or 'без текста'}")
        if not text.strip():
            raise SessionError(f"{name}: пустой ответ")
        return text

    def close(self) -> None:
        try:
            if self.process.stdin:
                self.process.stdin.close()
            self.process.wait(timeout=10)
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


def tool_failed(text: str) -> bool:
    try:
        payload = json.loads(text)
    except ValueError:
        return False
    return isinstance(payload, dict) and "error" in payload


def previous_state(out: Path) -> dict:
    path = out / "state.json"
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def run(server: dict, plan: dict, out: Path) -> tuple[int, list[str]]:
    out.mkdir(parents=True, exist_ok=True)
    log: list[str] = []
    state = {"command": server["command"], "plan": plan, "opened": None, "closed": False, "failed": False,
             "started": datetime.now(timezone.utc).isoformat()}
    prior = previous_state(out)
    if prior.get("opened"):
        log.append(f"предыдущий запуск: цель {prior['opened'].get('path')}, закрыта: {prior.get('closed')}")
    client = Client(server["command"])
    opened_here = False
    failed = False
    try:
        client.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "rea-session", "version": "0.2"}}, 60)
        client.notify("notifications/initialized", {})
        tools = {item["name"]: item.get("inputSchema", {}) for item in client.request("tools/list", {}, 120).get("tools", [])}
        log.append(f"инструментов: {len(tools)}")
        already_open = False
        if plan.get("open") and "binary_session" in tools and prior.get("opened", {}).get("path") == plan["open"].get("path"):
            try:
                session = json.loads(client.call("binary_session", {}, 120))
                already_open = bool(session.get("result", {}).get("open"))
            except (SessionError, ValueError):
                already_open = False
        steps: list[dict] = []
        if plan.get("open") and not already_open:
            steps.append({"tool": "open_binary", "args": plan["open"], "timeout": plan.get("open_timeout", 3600)})
        elif already_open:
            log.append("цель уже открыта: повторное открытие пропущено")
            state["opened"] = prior.get("opened")
        steps += plan.get("steps", [])
        for number, step in enumerate(steps, start=1):
            name, args = step["tool"], step.get("args", {})
            if name not in tools:
                raise SessionError(f"инструмент {name} не найден")
            check_args(name, args, tools[name])
            text = client.call(name, args, float(step.get("timeout", 600)))
            (out / f"{number:02d}-{name}.json").write_text(text, encoding="utf-8")
            if name == "open_binary":
                opened_here = True
                try:
                    payload = json.loads(text).get("result", {})
                except ValueError:
                    payload = {}
                state["opened"] = {"path": args.get("path"), "sha256": payload.get("sha256")}
            if tool_failed(text):
                failed = True
                log.append(f"{number:02d} {name}: ошибка в результате")
                break
            log.append(f"{number:02d} {name}: {len(text)} симв.")
        if plan.get("export") and not failed:
            check_args("export_evidence_bundle", {"path": plan["export"]}, tools.get("export_evidence_bundle", {}))
            text = client.call("export_evidence_bundle", {"path": plan["export"]}, 900)
            (out / "export.json").write_text(text, encoding="utf-8")
            if tool_failed(text):
                raise SessionError("экспорт бандла вернул ошибку")
            log.append("бандл доказательств экспортирован")
    except SessionError as error:
        log.append(f"ошибка: {error}")
        failed = True
    finally:
        should_close = plan["close"] if "close" in plan else opened_here
        if should_close:
            try:
                client.call("close_binary", {}, 1800)
                state["closed"] = True
                log.append("цель закрыта")
            except SessionError as error:
                log.append(f"закрытие цели: {error}")
                failed = True
        elif state.get("opened"):
            log.append("цель не закрывалась: открыта не этим запуском")
        client.close()
    state["failed"] = failed
    state["finished"] = datetime.now(timezone.utc).isoformat()
    (out / "state.json").write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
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
