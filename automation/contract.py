#!/usr/bin/env python3
"""Общий контракт CLI харнесса: один конверт результата, коды возврата, безопасный запуск команд.

Модуль используется скриптами скиллов `developer-*`. Он не решает, какие команды выполнять: это делает
операция. Модуль обеспечивает одинаковый результат, таймаут, полный журнал, ограниченный вывод и
маскирование секретов.

Конверт результата (stdout, JSON):
    contract, taskId, operation, status, duration, retryability, dryRun,
    checks, evidence, artifacts, changes, blockers, commands, limits

Статусы: ok | failed | blocked | timeout | dry-run
Коды возврата: 0 — ok или dry-run; 1 — failed; 2 — blocked; 3 — timeout;
64 — ошибка использования; 70 — внутренняя ошибка.

Правила:
  * команды запускаются списком аргументов без оболочки; аргументы не интерпретируются;
  * у каждой команды есть таймаут; при превышении группа процессов снимается;
  * полный вывод пишется в `.harness/state/<taskId>/<operation>/` с правами 0600 и маскируется;
    в конверт попадает только ограниченный хвост;
  * мутирующие операции без `--apply` ничего не меняют (dry-run) и требуют идентификатор поручения.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

CONTRACT = "harness-cli/1"
EXIT = {"ok": 0, "dry-run": 0, "failed": 1, "blocked": 2, "timeout": 3}
EXIT_USAGE = 64
EXIT_INTERNAL = 70
OUTPUT_MAX_CHARS = 4000
ENVELOPE_MAX_CHARS = 24000
CAPTURE_MAX_BYTES = 2 * 1024 * 1024
LOG_MAX_BYTES = int(os.environ.get("HARNESS_CLI_LOG_MAX_BYTES", 64 * 1024 * 1024))
POLL_SECONDS = 0.25
SECRET_NAME_RE = re.compile(r"(TOKEN|PASSWORD|PASSWD|SECRET|API_?KEY|PRIVATE_?KEY|CREDENTIAL)", re.I)
SECRET_VALUE_RES = (
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bglpat-[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"(?<=://)[^/\s:@]+:[^/\s@]+(?=@)"),
    re.compile(r"(?i)(authorization\s*:\s*(?:bearer|token|basic)\s+)[^\s\"']+"),
    re.compile(r"(?i)\b(password|passwd|token|secret|api[_-]?key)(\s*[=:]\s*)[\"']?[^\s\"',;]{8,}"),
)
URL_CREDENTIALS = re.compile(r"://([^/\s:@]+):([^/\s@]+)@([^/\s/:]+)")
PLACEHOLDER_HOSTS = {"example.com", "example.org", "example.net", "example.test", "example.ru", "localhost"}
# Правила высокой достоверности для проверки исходного кода: меньше ложных срабатываний на обычных присваиваниях.
SECRET_STRICT_RES = SECRET_VALUE_RES[:3] + (
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
)


class Blocked(Exception):
    """Операция остановлена: в списке уже есть блокер."""


class Masker:
    """Маскирование значений секретов в выводе и журнале."""

    def __init__(self, env: dict[str, str]):
        values = {env[name] for name in env if SECRET_NAME_RE.search(name) and len(env[name]) >= 6}
        self.values = sorted(values, key=len, reverse=True)

    def __call__(self, text: str) -> str:
        for value in self.values:
            text = text.replace(value, "[secret]")
        for pattern in SECRET_VALUE_RES[:-1]:
            text = pattern.sub(lambda match: (match.group(1) if match.lastindex else "") + "[secret]", text)
        return SECRET_VALUE_RES[-1].sub(lambda match: f"{match.group(1)}{match.group(2)}[secret]", text)


@dataclass
class CommandResult:
    argv: list[str]
    label: str
    exit_code: int | None
    duration: float
    timed_out: bool = False
    error: str | None = None
    stdout: str | None = None
    stdout_truncated: bool = False
    tail: str = ""
    truncated: bool = False
    logs: dict[str, str] = field(default_factory=dict)
    sha256: dict[str, str] = field(default_factory=dict)
    findings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and not self.timed_out and self.error is None


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_limited(path: Path, limit: int) -> tuple[str, bool]:
    with open(path, "rb") as stream:
        data = stream.read(limit + 1)
    return data[:limit].decode("utf-8", errors="replace"), len(data) > limit


def _read_tail(path: Path, limit: int) -> tuple[str, bool]:
    size = path.stat().st_size
    with open(path, "rb") as stream:
        if size > limit * 4:
            stream.seek(size - limit * 4)
        data = stream.read()
    text = data.decode("utf-8", errors="replace")
    return (text[-limit:], True) if len(text) > limit else (text, False)


def _open_private(path: Path):
    """Файл журнала создаётся сразу с правами 0600."""
    return os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb")


def _kill(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    proc.wait()


class Operation:
    """Одна операция CLI: накапливает проверки, доказательства, изменения и блокеры, затем печатает конверт."""

    def __init__(self, name: str, *, root: str | Path, task_id: str | None = None, dry_run: bool = False,
                 timeout: float = 300.0, output_max_chars: int = OUTPUT_MAX_CHARS):
        self.name = name
        self.root = Path(root).resolve()
        self.task_id = task_id
        self.dry_run = dry_run
        self.timeout = timeout
        self.output_max_chars = output_max_chars
        self.started = time.monotonic()
        self.checks: list[dict] = []
        self.evidence_items: list[dict] = []
        self.artifacts: list[dict] = []
        self.changes: list[dict] = []
        self.blockers: list[dict] = []
        self.commands: list[dict] = []
        self.timed_out = False
        self.mutated = False
        self._index = 0
        self._findings: list[str] = []
        self._masker = Masker(dict(os.environ))
        safe_task = re.sub(r"[^A-Za-z0-9._-]+", "-", task_id) if task_id else "local"
        self.log_dir = self.root / ".harness" / "state" / safe_task / name.replace(".", "-")

    # --- накопление результата ---

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        self.checks.append({"name": name, "status": "ok" if ok else "failed", "detail": detail})
        return ok

    def note(self, name: str, status: str, detail: str = "") -> None:
        """Проверка без логического значения: skipped, blocked, info."""
        if status not in ("skipped", "blocked", "info"):
            raise ValueError("note: допустимы skipped, blocked, info")
        self.checks.append({"name": name, "status": status, "detail": detail})

    def evidence(self, kind: str, ref: str | Path, description: str = "", sha256: str | None = None) -> None:
        item = {"kind": kind, "ref": self._ref(ref), "description": description}
        if sha256:
            item["sha256"] = sha256
        self.evidence_items.append(item)

    def artifact(self, path: str | Path) -> dict:
        target = Path(path).resolve()
        item = {"path": self._ref(target), "sha256": _sha256(target), "size": target.stat().st_size}
        self.artifacts.append(item)
        return item

    def change(self, path: str, action: str) -> None:
        self.changes.append({"path": path, "action": action})

    def blocker(self, code: str, message: str, action: str | None = None) -> None:
        item = {"code": code, "message": message}
        if action:
            item["action"] = action
        self.blockers.append(item)

    def guard(self) -> None:
        """Вызывается перед мутацией: при наличии блокеров операция останавливается."""
        if self.blockers:
            raise Blocked()

    def require_task_id(self) -> bool:
        if self.task_id:
            return True
        self.blocker("task-id-missing", "для мутирующей операции нужен идентификатор поручения",
                     "передать `--task-id` или переменную `HARNESS_TASK_ID`")
        return False

    # --- запуск команд ---

    def run(self, argv: list[str], *, label: str | None = None, cwd: str | Path | None = None, timeout: float | None = None,
            capture: bool = False, stdin: str | None = None, env: dict[str, str] | None = None, inspect=None) -> CommandResult:
        """Запуск команды. `inspect` — функция построчной проверки сырого stdout до маскирования:
        возвращаемые ею строки собираются в `result.findings` (например, сработавшие правила поиска секретов)."""
        if not isinstance(argv, list) or not argv or not all(isinstance(item, str) for item in argv):
            raise TypeError("argv — непустой список строк")
        if any("\x00" in item for item in argv):
            raise ValueError("аргументы не могут содержать NUL")
        self._index += 1
        label = label or Path(argv[0]).name
        safe = re.sub(r"[^a-z0-9-]+", "-", label.lower()).strip("-") or "command"
        self._ensure_log_dir()
        out_path = self.log_dir / f"{self._index:02d}-{safe}.out"
        err_path = self.log_dir / f"{self._index:02d}-{safe}.err"
        limit = self.timeout if timeout is None else timeout
        child_env = dict(os.environ)
        if env:
            child_env.update(env)
        started = time.monotonic()
        result = CommandResult(argv=list(argv), label=label, exit_code=None, duration=0.0)
        start_findings = len(self._findings)
        timed_out = oversized = False
        with _open_private(out_path) as out, _open_private(err_path) as err:
            try:
                proc = subprocess.Popen(argv, cwd=str(cwd or self.root), stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                                        stdout=out, stderr=err, env=child_env, start_new_session=True)
            except (OSError, ValueError) as error:
                result.error = f"не удалось запустить {argv[0]}: {error}"
                result.duration = round(time.monotonic() - started, 3)
                out.write(result.error.encode())
                self._collect(result, out_path, err_path, capture, inspect)
                self.commands.append(self._command_entry(result))
                return result
            if stdin is not None and proc.stdin is not None:
                try:
                    proc.stdin.write(stdin.encode())
                    proc.stdin.close()
                except (BrokenPipeError, OSError):
                    pass
            deadline = started + limit
            while True:
                try:
                    proc.wait(timeout=POLL_SECONDS)
                    break
                except subprocess.TimeoutExpired:
                    if time.monotonic() >= deadline:
                        timed_out = True
                        _kill(proc)
                        break
                    if out_path.stat().st_size + err_path.stat().st_size > LOG_MAX_BYTES:
                        oversized = True
                        _kill(proc)
                        break
        result.duration = round(time.monotonic() - started, 3)
        result.exit_code = proc.returncode
        result.timed_out = timed_out
        if timed_out:
            self.timed_out = True
        oversized = oversized or out_path.stat().st_size + err_path.stat().st_size > LOG_MAX_BYTES
        self._collect(result, out_path, err_path, capture, inspect)
        result.findings = self._findings[start_findings:]
        if timed_out:
            result.error = f"превышен таймаут {limit:g} с"
        elif oversized:
            self.blocker("output-too-large", f"вывод команды `{label}` превысил предел журнала {LOG_MAX_BYTES} байт",
                         "сократить вывод команды или разбить операцию")
        self.commands.append(self._command_entry(result))
        return result

    def write_private(self, name: str, text: str) -> Path:
        """Служебный файл операции (например, тело запроса) в каталоге журнала, права 0600."""
        self._ensure_log_dir()
        path = self.log_dir / name
        with _open_private(path) as stream:
            stream.write(text.encode("utf-8"))
        return path

    def _ensure_log_dir(self) -> None:
        # Каталог состояния выводится из журнала, а не из корня операции: журнал может быть
        # перенаправлен в корень проекта, и тогда `.harness/state` не должен появляться в
        # репозитории компонента.
        state = self.log_dir.parent.parent
        state.mkdir(parents=True, exist_ok=True)
        gitignore = state / ".gitignore"
        if not gitignore.exists():
            gitignore.write_text("*\n!.gitignore\n", encoding="utf-8")
        self.log_dir.mkdir(parents=True, exist_ok=True)
        for path in (state, self.log_dir):
            try:
                os.chmod(path, 0o700)
            except OSError:
                pass

    def _collect(self, result: CommandResult, out_path: Path, err_path: Path, capture: bool, inspect=None) -> None:
        for path in (out_path, err_path):
            self._mask_file(path, inspect if path == out_path else None)
            os.chmod(path, 0o600)
            result.logs[path.suffix.lstrip(".")] = self._ref(path)
            result.sha256[path.suffix.lstrip(".")] = _sha256(path)
        out_text, out_truncated = _read_tail(out_path, self.output_max_chars)
        err_text, err_truncated = _read_tail(err_path, self.output_max_chars // 2)
        parts = [out_text] + ([f"[stderr]\n{err_text}"] if err_text.strip() else [])
        result.tail = "\n".join(parts)
        result.truncated = out_truncated or err_truncated
        if capture:
            result.stdout, result.stdout_truncated = _read_limited(out_path, CAPTURE_MAX_BYTES)
        self.evidence("log", out_path, f"полный вывод `{result.label}`", result.sha256["out"])

    def _mask_file(self, path: Path, inspect=None) -> None:
        """Маскирование журнала построчно, без загрузки большого файла в память."""
        temp = path.with_name(path.name + ".masked")
        with open(path, "r", encoding="utf-8", errors="replace") as source, _open_private(temp) as target:
            for line in source:
                if inspect:
                    self._findings.extend(inspect(line))
                target.write(self._masker(line).encode("utf-8"))
        os.replace(temp, path)

    def _command_entry(self, result: CommandResult) -> dict:
        return {"label": result.label, "argv": [self._masker(item) for item in result.argv], "exitCode": result.exit_code,
                "duration": result.duration, "timedOut": result.timed_out, "error": result.error, "logs": result.logs,
                "tail": result.tail, "truncated": result.truncated}

    def _ref(self, path: str | Path) -> str:
        target = Path(path)
        if not target.is_absolute():
            return target.as_posix()
        try:
            return target.resolve().relative_to(self.root).as_posix()
        except ValueError:
            return target.as_posix()

    # --- завершение ---

    def envelope(self, status: str | None = None, retryability: str | None = None) -> dict:
        if status is None:
            if self.blockers:
                status = "blocked"
            elif self.timed_out:
                status = "timeout"
            elif any(item["status"] == "failed" for item in self.checks):
                status = "failed"
            else:
                status = "ok"
            if status == "ok" and self.dry_run:
                status = "dry-run"
        if status not in EXIT:
            raise ValueError(f"неизвестный статус {status}")
        if retryability is None:
            if status == "blocked":
                retryability = "after-action"
            elif self.mutated:
                retryability = "no"
            else:
                retryability = "yes"
        budget = ENVELOPE_MAX_CHARS
        for entry in reversed(self.commands):
            if len(entry["tail"]) > budget:
                entry["tail"] = entry["tail"][-budget:] if budget > 0 else ""
                entry["truncated"] = True
            budget -= len(entry["tail"])
        return {
            "contract": CONTRACT,
            "taskId": self.task_id,
            "operation": self.name,
            "status": status,
            "duration": round(time.monotonic() - self.started, 3),
            "retryability": retryability,
            "dryRun": self.dry_run,
            "checks": self.checks,
            "evidence": self.evidence_items,
            "artifacts": self.artifacts,
            "changes": self.changes,
            "blockers": self.blockers,
            "commands": self.commands,
            "limits": {"outputMaxChars": self.output_max_chars, "envelopeMaxChars": ENVELOPE_MAX_CHARS,
                       "captureMaxBytes": CAPTURE_MAX_BYTES, "logMaxBytes": LOG_MAX_BYTES, "timeoutSeconds": self.timeout},
        }

    def finish(self, status: str | None = None, retryability: str | None = None, exit_code: int | None = None) -> int:
        envelope = self.envelope(status, retryability)
        text = json.dumps(envelope, ensure_ascii=False, indent=2)
        if self.commands:
            self._ensure_log_dir()
            result_path = self.log_dir / "result.json"
            result_path.write_text(text + "\n", encoding="utf-8")
            os.chmod(result_path, 0o600)
        print(text)
        return EXIT[envelope["status"]] if exit_code is None else exit_code


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):  # ошибка использования — отдельный код возврата
        self.print_usage(sys.stderr)
        self.exit(EXIT_USAGE, f"{self.prog}: ошибка использования: {message}\n")


def secret_findings(text: str, *, strict: bool = False) -> list[str]:
    """Сработавшие правила поиска секретов (без самих значений).

    `strict` — только признаки высокой достоверности (форматы токенов, закрытые ключи, учётные данные
    в URL на реальных хостах): этот режим используется для проверки исходного кода и diff.
    """
    rules = SECRET_STRICT_RES if strict else SECRET_VALUE_RES
    found = [f"rule-{index}" for index, pattern in enumerate(rules, start=1) if pattern.search(text)]
    if strict and any(match.group(3).lower() not in PLACEHOLDER_HOSTS for match in URL_CREDENTIALS.finditer(text)):
        found.append("url-credentials")
    return found


def cli(operation: str, handler, *, mutating: bool | tuple[str, ...] = False, description: str | None = None,
        timeout: float = 300.0, subcommands: tuple[str, ...] | None = None, arguments=None) -> int:
    """Точка входа скрипта: общие аргументы, запуск обработчика, вывод конверта и код возврата.

    `subcommands` — имена операций скрипта: конверт получает имя `<operation>.<команда>`; `mutating` для них
    задаётся множеством имён. `--task` — файл поручения (JSON) с полем `id`: его идентификатор становится
    `taskId`, а сам объект доступен обработчику как `op.task`. `arguments` — функция, добавляющая
    собственные аргументы скрипта в общий разбор.
    """
    parser = _Parser(description=description or handler.__doc__ or operation,
                     formatter_class=argparse.RawDescriptionHelpFormatter)
    if subcommands:
        parser.add_argument("command", choices=subcommands, help="операция")
    parser.add_argument("--root", default=".", help="корень проекта")
    parser.add_argument("--task-id", default=os.environ.get("HARNESS_TASK_ID"), help="идентификатор поручения")
    parser.add_argument("--task", default=None, help="файл поручения (JSON) с полем id")
    parser.add_argument("--timeout", type=float, default=timeout, help="таймаут операции в секундах")
    if mutating:
        parser.add_argument("--apply", action="store_true", help="выполнить изменения; без флага — dry-run")
    if arguments:
        arguments(parser)
    args = parser.parse_args()
    name = f"{operation}.{args.command}" if subcommands else operation
    is_mutating = args.command in mutating if isinstance(mutating, tuple) else bool(mutating)
    task = None
    if args.task:
        try:
            task = json.loads(Path(args.task).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            parser.error(f"--task: {error}")
        if not isinstance(task, dict) or not isinstance(task.get("id"), str) or not task["id"].strip():
            parser.error("--task: нужен объект с непустым полем id")
    op = Operation(name, root=args.root, task_id=args.task_id or (task["id"] if task else None),
                   dry_run=is_mutating and not args.apply, timeout=args.timeout)
    op.task = task
    if is_mutating:
        op.require_task_id()
    try:
        handler(op, args)
    except Blocked:
        return op.finish()
    except Exception as error:  # внутренняя ошибка скрипта — не блокер и не провал проверки
        op.blocker("internal-error", f"{type(error).__name__}: {error}")
        return op.finish(status="failed", retryability="after-action", exit_code=EXIT_INTERNAL)
    return op.finish()
