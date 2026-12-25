#!/usr/bin/env python3
"""Операции CI для проекта: status, wait, failures, logs, artifacts, retry.

Все операции возвращают конверт общего контракта (`automation/contract.py`).
Токен Gitea берётся из переменной окружения (по умолчанию `GITEA_TOKEN`), адрес — из `--url` или `GITEA_URL`.
Значение токена не печатается; журналы заданий очищаются и сохраняются в `.harness/state/`.

Использование:
    python3 developer-ci/scripts/ci.py status --repo owner/repo --run <id> [--url <адрес Gitea>]
    python3 developer-ci/scripts/ci.py wait --repo owner/repo --run <id> [--timeout 1800] [--interval 20]
    python3 developer-ci/scripts/ci.py failures --repo owner/repo --run <id>
    python3 developer-ci/scripts/ci.py logs --repo owner/repo --job <id> [--tail 200]
    python3 developer-ci/scripts/ci.py artifacts --repo owner/repo --run <id> [--download <каталог>]
    python3 developer-ci/scripts/ci.py retry --repo owner/repo --run <id> --job <id> --task-id <id> --apply
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

# Общий контракт загружается по пути под своим именем: в одном процессе с офисным контрактом
# имя `contract` уже занято.
_CONTRACT_PATH = Path(__file__).resolve().parents[4] / "automation" / "contract.py"
_spec = importlib.util.spec_from_file_location("harness_contract", _CONTRACT_PATH)
_contract = importlib.util.module_from_spec(_spec)
sys.modules.setdefault("harness_contract", _contract)
_spec.loader.exec_module(_contract)
Blocked, Operation, cli = _contract.Blocked, _contract.Operation, _contract.cli

COMMANDS = ("status", "wait", "failures", "logs", "artifacts", "retry")
MUTATING = ("retry",)
SAFE_REPO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")
REPORT = re.compile(r"CI-REPORT (\{.*\})\s*$")
SECRET_PATTERNS = (
    (re.compile(r"(?i)(authorization:\s*(?:token|bearer)\s+)\S+"), r"\1[secret]"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"), "[secret]"),
    (re.compile(r"\bgitea_[A-Za-z0-9]{20,}"), "[secret]"),
    (re.compile(r"x-access-token:[^@\s]+@"), "x-access-token:[secret]@"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "[secret]"),
)
CATEGORY_KIND = {"environment": "stand", "access": "access", "code": "code"}


class ApiError(Exception):
    """Ошибка обращения к API: сообщение не содержит токен."""


class Api:
    """Клиент API Gitea; транспорт можно подменить в тестах."""

    def __init__(self, url: str, token: str, fetch=None) -> None:
        self.url, self.token = url.rstrip("/"), token
        self.fetch = fetch or self._fetch

    def _fetch(self, method: str, path: str, raw: bool):
        request = urllib.request.Request(self.url + "/api/v1" + path, method=method)
        request.add_header("Authorization", "token " + self.token)
        request.add_header("Accept", "application/octet-stream" if raw else "application/json")
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                body = response.read()
        except urllib.error.HTTPError as error:
            raise ApiError(f"{method} {path} -> HTTP {error.code}") from None
        except urllib.error.URLError as error:
            raise ApiError(f"{method} {path}: {error.reason}") from None
        return body if raw else json.loads(body.decode() or "null")

    def get(self, path: str, raw: bool = False):
        return self.fetch("GET", path, raw)

    def post(self, path: str):
        return self.fetch("POST", path, False)


def make_api(args) -> Api:
    token = os.environ.get(args.token_env, "")
    url = args.url or os.environ.get("GITEA_URL", "")
    if not token:
        raise ApiError(f"нет токена в переменной {args.token_env}")
    if not url:
        raise ApiError("не задан адрес Gitea")
    return Api(url, token)


def job_state(job: dict) -> str:
    status, conclusion = job.get("status"), job.get("conclusion")
    if status in ("queued", "waiting", "blocked"):
        return "queued"
    if status in ("in_progress", "running"):
        return "running"
    return {"success": "passed", "failure": "failed", "cancelled": "cancelled",
            "timed_out": "timed_out", "skipped": "skipped"}.get(conclusion, "unknown")


def clean(text: str, token: str) -> str:
    if token:
        text = text.replace(token, "[secret]")
    for pattern, replacement in SECRET_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def parse_report(log: str) -> dict | None:
    """Последняя строка CI-REPORT из журнала задания."""
    found = None
    for line in log.splitlines():
        match = REPORT.search(line)
        if match:
            try:
                found = json.loads(match.group(1))
            except json.JSONDecodeError:
                continue
    return found


def diagnose(job: dict, log: str, labels: set[str] | None) -> dict:
    """Короткий диагноз: очередь, сбой стенда, ошибка кода, тест, таймаут, отсутствие доступа."""
    state = job_state(job)
    name = job.get("name") or str(job.get("id"))
    if state == "queued":
        missing = [str(item) for item in job.get("labels") or [] if labels is not None and str(item) not in labels]
        if missing:
            return {"kind": "stand", "text": f"{name}: нет раннера с меткой {', '.join(missing)} — стенд не поднят или не зарегистрирован"}
        return {"kind": "queue", "text": f"{name}: ждёт свободного раннера"}
    if state == "running":
        return {"kind": "running", "text": f"{name}: выполняется"}
    if state == "passed":
        return {"kind": "passed", "text": f"{name}: успешно"}
    if state == "skipped":
        return {"kind": "skipped", "text": f"{name}: пропущено по условию"}
    if state == "cancelled":
        return {"kind": "cancelled", "text": f"{name}: отменено"}
    if state == "timed_out":
        return {"kind": "timeout", "text": f"{name}: превышен таймаут задания"}
    report = parse_report(log)
    if report and report.get("status") == "failed":
        category = report.get("category", "code")
        kind = CATEGORY_KIND.get(category, "code")
        error = str(report.get("error", ""))
        if kind == "code" and re.search(r"(?i)\btest\b|тест", error):
            kind = "test"
        prefix = {"stand": "сбой стенда", "access": "нет доступа", "test": "тесты не прошли", "code": "ошибка кода"}[kind]
        return {"kind": kind, "text": f"{name}: {prefix}: {error[:240]}"}
    lowered = log.lower()
    if "test result: failed" in lowered or "error: test failed" in lowered:
        return {"kind": "test", "text": f"{name}: тесты не прошли"}
    if "could not compile" in lowered or "error[e" in lowered:
        return {"kind": "code", "text": f"{name}: ошибка сборки"}
    if "http 401" in lowered or "http 403" in lowered or "permission denied" in lowered:
        return {"kind": "access", "text": f"{name}: нет доступа"}
    if "no runner" in lowered or "not found" in lowered:
        return {"kind": "stand", "text": f"{name}: раннер или стенд недоступен"}
    return {"kind": "code", "text": f"{name}: задание завершилось с ошибкой"}


def resolve_run(args, api: Api) -> dict:
    if args.run:
        return api.get(f"/repos/{args.repo}/actions/runs/{int(args.run)}")
    if args.sha:
        runs = api.get(f"/repos/{args.repo}/actions/runs?limit=50")
        items = runs.get("workflow_runs") if isinstance(runs, dict) else runs
        matches = [item for item in items or [] if item.get("head_sha") == args.sha]
        if not matches:
            raise ApiError(f"нет прогона для коммита {args.sha[:12]}")
        return matches[0]
    raise ApiError("нужен --run или --sha")


def list_jobs(repo: str, run_id: int, api: Api) -> list[dict]:
    data = api.get(f"/repos/{repo}/actions/runs/{run_id}/jobs")
    return list(data.get("jobs") if isinstance(data, dict) else data or [])


def fetch_log(repo: str, job_id: int, api: Api) -> str:
    return api.get(f"/repos/{repo}/actions/jobs/{job_id}/logs", raw=True).decode("utf-8", "replace")


def runner_labels(repo: str, api: Api) -> set[str] | None:
    try:
        data = api.get(f"/repos/{repo}/actions/runners")
    except ApiError:
        return None
    items = data.get("runners") if isinstance(data, dict) else data
    labels: set[str] = set()
    for item in items or []:
        labels.update(str(label.get("name")) for label in item.get("labels") or [])
    return labels


def save_log(op, job_id: int, text: str) -> Path:
    return op.write_private(f"job-{job_id}.log", text)


def summarize(op, args, api: Api, run: dict, failures_only: bool) -> None:
    jobs = list_jobs(args.repo, run["id"], api)
    labels = runner_labels(args.repo, api)
    failed = 0
    for job in jobs:
        state = job_state(job)
        if state in ("passed", "skipped"):
            if not failures_only:
                op.check(f"job-{job['id']}", True, diagnose(job, "", labels)["text"])
            continue
        log = ""
        if state == "failed":
            log = clean(fetch_log(args.repo, job["id"], api), api.token)
        text = diagnose(job, log, labels)["text"] + f" — {job.get('html_url') or ''}"
        if state in ("cancelled", "queued", "running"):
            # отмена и ожидание — не провал проверки: состояние отражается в отчёте
            op.note(f"job-{job['id']}", "info", text)
            continue
        failed += 1
        op.check(f"job-{job['id']}", False, text)
        if log:
            op.evidence("log", save_log(op, job["id"], log), "очищенный журнал задания")
    if not failed:
        op.note("failures", "info", "проваленных заданий нет" if len(jobs) == len([1 for job in jobs if job_state(job) in ("passed", "skipped")]) else "проваленных заданий нет; есть ожидающие или отменённые")


def op_status(op, args, api: Api) -> None:
    run = resolve_run(args, api)
    conclusion = f" / {run.get('conclusion')}" if run.get("conclusion") else ""
    op.note("run", "info", f"прогон {run['id']}: {run.get('status')}{conclusion}")
    for job in list_jobs(args.repo, run["id"], api):
        runner = f", раннер {job['runner_name']}" if job.get("runner_name") else ""
        op.note(f"job-{job['id']}", "info", f"{job.get('name')}: {job_state(job)}{runner}")


def op_wait(op, args, api: Api) -> None:
    deadline = time.monotonic() + float(args.timeout)
    while True:
        run = resolve_run(args, api)
        if run.get("status") == "completed":
            break
        if time.monotonic() >= deadline:
            op.timed_out = True
            op.note("run", "info", f"прогон {run['id']} не завершён за {float(args.timeout):g} с: {run.get('status')}")
            return
        time.sleep(float(args.interval))
    summarize(op, args, api, run, failures_only=False)


def op_failures(op, args, api: Api) -> None:
    run = resolve_run(args, api)
    if run.get("status") != "completed":
        op.note("run", "info", f"прогон {run['id']} ещё выполняется: {run.get('status')}")
        labels = runner_labels(args.repo, api)
        for job in list_jobs(args.repo, run["id"], api):
            if job_state(job) not in ("passed", "skipped"):
                op.note(f"job-{job['id']}", "info", diagnose(job, "", labels)["text"])
        return
    summarize(op, args, api, run, failures_only=True)


def op_logs(op, args, api: Api) -> None:
    if not args.job:
        raise ApiError("нужен --job")
    text = clean(fetch_log(args.repo, int(args.job), api), api.token)
    path = save_log(op, int(args.job), text)
    tail = "\n".join(text.splitlines()[-int(args.tail):])
    op.note("tail", "info", tail[-op.output_max_chars:])
    op.evidence("log", path, "очищенный журнал задания")


def op_artifacts(op, args, api: Api) -> None:
    run = resolve_run(args, api)
    data = api.get(f"/repos/{args.repo}/actions/runs/{run['id']}/artifacts")
    items = list(data.get("artifacts") if isinstance(data, dict) else data or [])
    for item in items:
        op.note(f"artifact-{item['id']}", "info",
                f"{item['name']}: {item.get('size_in_bytes')} байт, хранение до {item.get('expires_at')}")
    if args.download:
        target = Path(args.download)
        target.mkdir(parents=True, exist_ok=True)
        for item in items:
            blob = api.get(f"/repos/{args.repo}/actions/artifacts/{item['id']}/zip", raw=True)
            path = target / f"{item['name']}.zip"
            path.write_bytes(blob)
            op.artifact(path)


def retry_state(op) -> Path:
    return op.root / ".harness" / "state" / "ci" / "retries.json"


def retry_count(op, key: str) -> int:
    path = retry_state(op)
    if not path.is_file():
        return 0
    try:
        return int(json.loads(path.read_text(encoding="utf-8")).get(key, 0))
    except (OSError, ValueError, TypeError):
        return 0


def retry_store(op, key: str, value: int) -> None:
    path = retry_state(op)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    data[key] = value
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.chmod(path, 0o600)


def op_retry(op, args, api: Api) -> None:
    if not args.job:
        raise ApiError("нужен --job")
    run = resolve_run(args, api)
    job_id = int(args.job)
    jobs = {item["id"]: item for item in list_jobs(args.repo, run["id"], api)}
    job = jobs.get(job_id)
    if not job:
        raise ApiError(f"в прогоне {run['id']} нет задания {job_id}")
    if run.get("status") != "completed":
        op.blocker("run-active", f"прогон {run['id']} ещё не завершён ({run.get('status')})",
                   "дождаться завершения: ci.py wait")
        raise Blocked()
    if job_state(job) not in ("failed", "cancelled", "timed_out"):
        op.blocker("job-not-failed", f"задание {job.get('name')} в состоянии {job_state(job)}: повторять можно только проваленное",
                   "выбрать проваленное задание")
        raise Blocked()
    key = f"{args.repo}/{run['id']}/{job_id}"
    used = retry_count(op, key)
    if used >= int(args.max):
        op.blocker("retry-limit", f"задание {job.get('name')} уже перезапускалось {used} раз(а) при лимите {args.max}",
                   "исправить причину и запустить новый прогон новым коммитом")
        raise Blocked()
    if op.dry_run:
        op.note("retry", "info", f"будет перезапущено задание {job.get('name')} (попытка {used + 1} из {args.max})")
        return
    api.post(f"/repos/{args.repo}/actions/runs/{run['id']}/jobs/{job_id}/rerun")
    retry_store(op, key, used + 1)
    op.mutated = True
    op.note("retry", "info", f"задание {job.get('name')} перезапущено (попытка {used + 1} из {args.max})")


HANDLERS = {"status": op_status, "wait": op_wait, "failures": op_failures, "logs": op_logs,
            "artifacts": op_artifacts, "retry": op_retry}


def handle(op, args) -> None:
    if not SAFE_REPO.match(args.repo or ""):
        op.blocker("repo", f"недопустимое имя репозитория: {args.repo}")
        raise Blocked()
    try:
        api = make_api(args)
        HANDLERS[args.command](op, args, api)
    except ApiError as error:
        op.blocker("api", str(error), "проверить адрес, токен, идентификаторы прогона и задания")
        raise Blocked() from None


def arguments(parser) -> None:
    parser.add_argument("--repo", required=True, help="репозиторий owner/name")
    parser.add_argument("--run", type=int, help="идентификатор прогона")
    parser.add_argument("--sha", help="SHA коммита: берётся последний прогон этого коммита")
    parser.add_argument("--job", type=int, help="идентификатор задания")
    parser.add_argument("--url", help="адрес Gitea; по умолчанию переменная GITEA_URL")
    parser.add_argument("--token-env", default="GITEA_TOKEN", help="переменная окружения с токеном")
    parser.add_argument("--interval", type=float, default=20.0, help="интервал опроса при ожидании, с")
    parser.add_argument("--tail", type=int, default=200, help="число последних строк журнала")
    parser.add_argument("--download", help="каталог для скачивания артефактов")
    parser.add_argument("--max", type=int, default=1, help="лимит повторных запусков задания")


if __name__ == "__main__":
    raise SystemExit(cli("ci", handle, mutating=MUTATING, subcommands=COMMANDS, arguments=arguments, timeout=1800.0))
