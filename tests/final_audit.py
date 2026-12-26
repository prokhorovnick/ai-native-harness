#!/usr/bin/env python3
"""Итоговая статическая проверка поставки (W7.06): секреты, привязки, состояние дерева.

Проверяет отслеживаемые файлы репозитория:
  * секреты — по шаблонам приватных ключей, токенов и строк доступа (значение не печатается);
  * привязки — маркеры прошлых проектов и окружений из `tests/portability-markers.txt` в области поставки
    (`--scope`, по умолчанию `agents/`, `skills/`, `automation/`, `README.md`); вне области маркеры только
    подсчитываются по каталогам — архивы и фикстуры прошлых проектов хранятся намеренно;
  * переносимость — `check_portability.py` (публичные адреса, домены, версии);
  * дерево — чистота рабочей копии и совпадение HEAD с удалённой веткой.

Сценарий не решает, является ли совпадение настоящим секретом: он перечисляет места (шаблон, файл, строка),
а вывод делает человек в отчёте. Код возврата 1, если найдено совпадение секрета, привязка, ошибка
переносимости, грязное дерево или расхождение с удалённой веткой.

Запуск: python3 tests/final_audit.py --repo /data/projects/ai-native-harness --json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORTABILITY = ROOT / "skills" / "methodologist" / "methodologist-harness-guard" / "scripts" / "check_portability.py"
SECRET_PATTERNS = {
    "private_key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    "github_token": r"\bgh[pousr]_[A-Za-z0-9]{20,}",
    "gitea_token": r"\bgitea_[A-Za-z0-9]{20,}",
    "gitlab_token": r"\bglpat-[A-Za-z0-9_\-]{20,}",
    "aws_key": r"\bAKIA[0-9A-Z]{16}\b",
    "jwt": r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}",
    # плейсхолдеры вида <user>:<pass> и исходный текст регулярных выражений секретом не считаются
    "basic_auth_url": r"\b[a-z][a-z0-9+.\-]*://[A-Za-z0-9._~%+-]+:[A-Za-z0-9._~%+-]+@",
    "access_token_url": r"x-access-token:[A-Za-z0-9_\-]{8,}@",
}


def git(repo: Path, *args: str) -> str:
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=120)
    return result.stdout.strip() if result.returncode == 0 else ""


def tracked(repo: Path) -> list[Path]:
    files = []
    for name in git(repo, "ls-files").split("\n"):
        path = repo / name
        if name and path.is_file() and path.stat().st_size <= 4_000_000:
            files.append(path)
    return files


def scan(repo: Path, patterns: dict[str, str], scope: tuple[str, ...] | None = None,
         skip: set[str] | None = None) -> list[dict]:
    """Совпадения в отслеживаемых файлах; `scope` — префиксы путей (None — весь репозиторий)."""
    found = []
    compiled = {name: re.compile(pattern) for name, pattern in patterns.items()}
    for path in tracked(repo):
        relative = path.relative_to(repo).as_posix()
        if skip and relative in skip:
            continue
        if scope is not None and not any(relative == item.rstrip("/") or relative.startswith(item) for item in scope):
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for number, line in enumerate(text.split("\n"), 1):
            for name, regex in compiled.items():
                if regex.search(line):
                    found.append({"kind": name, "file": relative, "line": number})
    return found


def by_directory(rows: list[dict]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        top = row["file"].split("/", 1)[0] if "/" in row["file"] else "(корень)"
        counts[top] = counts.get(top, 0) + 1
    return dict(sorted(counts.items()))


def markers() -> tuple[list[str], set[str]]:
    names, excluded = [], set()
    for line in (ROOT / "tests" / "portability-markers.txt").read_text(encoding="utf-8").split("\n"):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("!"):
            excluded.add(line[1:])
        else:
            names.append(line)
    return names, excluded


def tree_state(repo: Path, branch: str) -> dict:
    """Чистота рабочей копии и совпадение HEAD с удалённой веткой.

    Если удалённый репозиторий требует учётных данных, токен берётся из переменной окружения
    `AUDIT_GIT_TOKEN` (в аргументах и выводе он не появляется). Без токена и без доступа
    удалённый SHA не проверяется — это отмечается как проблема, а не как совпадение.
    """
    status = [line for line in git(repo, "status", "--porcelain").split("\n") if line]
    head = git(repo, "rev-parse", "HEAD")
    command = ["git", "-C", str(repo), "ls-remote", "origin", f"refs/heads/{branch}"]
    if os.environ.get("AUDIT_GIT_TOKEN"):
        # помощник читает токен из окружения: значение не попадает в аргументы и вывод
        command[3:3] = ["-c", "credential.helper=",
                        "-c", "credential.helper=!f() { echo username=x; echo password=$AUDIT_GIT_TOKEN; }; f"]
    result = subprocess.run(command, capture_output=True, text=True, timeout=120)
    remote = result.stdout.strip().split("\t")[0] if result.returncode == 0 else ""
    return {"branch": branch, "head": head, "remote": remote, "clean": not status,
            "remote_checked": bool(remote), "matches_remote": bool(head) and head == remote,
            "changes": status[:40]}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, action="append", required=True)
    parser.add_argument("--branch", default="main")
    parser.add_argument("--scope", default="agents/,skills/,automation/,README.md",
                        help="префиксы области поставки через запятую; пустая строка — весь репозиторий")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    scope = tuple(item for item in args.scope.split(",") if item) or None
    names, excluded = markers()
    marker_patterns = {f"marker:{name}": re.escape(name) for name in names}
    report = {"scope": list(scope) if scope else "весь репозиторий", "repos": []}
    problems = 0
    for repo in args.repo:
        repo = repo.resolve()
        secrets = scan(repo, SECRET_PATTERNS)
        bindings = scan(repo, marker_patterns, scope=scope, skip=excluded)
        outside = scan(repo, marker_patterns, skip=excluded) if scope else []
        item = {"repo": str(repo), "files": len(tracked(repo)), "secrets": secrets, "bindings": bindings,
                "markers_outside_scope": by_directory([row for row in outside if row not in bindings]),
                "tree": tree_state(repo, args.branch)}
        if repo == ROOT:
            proc = subprocess.run([sys.executable, "-B", str(PORTABILITY), "--root", str(repo), "--json"],
                                  capture_output=True, text=True, timeout=300)
            item["portability"] = json.loads(proc.stdout or "{}")
            item["portability"]["exit"] = proc.returncode
        problems += len(secrets) + len(bindings) + (0 if item["tree"]["clean"] and item["tree"]["matches_remote"] else 1)
        if not item["tree"]["remote_checked"]:
            print(f"удалённый SHA не проверен для {repo}: нет доступа к origin", file=sys.stderr)
        if "portability" in item and item["portability"].get("errors"):
            problems += len(item["portability"]["errors"])
        report["repos"].append(item)
    report["problems"] = problems
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        for item in report["repos"]:
            tree = item["tree"]
            print(f"{item['repo']}: файлов {item['files']}, секретов {len(item['secrets'])}, привязок в области "
                  f"{len(item['bindings'])}, дерево {'чистое' if tree['clean'] else 'грязное'}, "
                  f"HEAD {'совпадает' if tree['matches_remote'] else ('не проверен' if not tree['remote_checked'] else 'расходится')}")
            for row in item["secrets"] + item["bindings"]:
                print(f"   {row['kind']}: {row['file']}:{row['line']}")
            if item["markers_outside_scope"]:
                print(f"   маркеры вне области (архивы и фикстуры): {item['markers_outside_scope']}")
            if "portability" in item:
                print(f"   переносимость: ошибок {len(item['portability'].get('errors') or [])}")
            for line in tree["changes"]:
                print(f"   изменение: {line}")
        print(f"проблем: {problems}")
    return 0 if problems == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
