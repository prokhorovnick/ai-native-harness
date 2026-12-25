#!/usr/bin/env python3
"""Ворота конвейера: Conventional Commits, тег релиза, формат, статический анализ, unit-тесты."""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

# Каталог скрипта в путях импорта: встраиваемый Python на Windows не добавляет его сам.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import (ROOT, Failure, api, env, failure_report, profile, prune_cache, repo, report, run, say,
                    scan_secrets, semver, target_dir)

CONVENTIONAL = re.compile(r"^(feat|fix|perf|refactor|docs|chore|ci|build|test|style|revert)(\([^)]+\))?!?: .+")


def check_commits(number: str) -> dict:
    """П1: все коммиты MR — Conventional Commits."""
    page, checked = 1, 0
    while True:
        batch = api("GET", f"/repos/{repo()}/pulls/{number}/commits?limit=50&page={page}")
        if not batch:
            break
        for item in batch:
            subject = item["commit"]["message"].splitlines()[0]
            checked += 1
            if not CONVENTIONAL.match(subject):
                raise Failure(f"коммит {item['sha'][:8]} не Conventional Commit: «{subject}»")
        page += 1
    if not checked:
        raise Failure("в MR нет коммитов")
    say(f"Conventional Commits: проверено коммитов {checked}")
    return {"commits": checked}


def release_tags() -> list[str]:
    tags, page = [], 1
    while True:
        batch = api("GET", f"/repos/{repo()}/tags?limit=50&page={page}")
        if not batch:
            break
        tags.extend(item["name"] for item in batch if semver(item["name"]))
        page += 1
    return tags


def check_tag(tag: str) -> dict:
    """П2–П4: формат тега, принадлежность коммита main, монотонность."""
    if not semver(tag):
        raise Failure(f"тег {tag} не соответствует формату vMAJOR.MINOR.PATCH")
    compare = api("GET", f"/repos/{repo()}/compare/main...{env('GITHUB_SHA')}")
    if compare.get("ahead_by"):
        raise Failure(f"коммит тега {tag} не принадлежит main (ahead_by={compare.get('ahead_by')})")
    previous = sorted(release_tags(), key=semver)
    if previous and semver(tag) < semver(previous[-1]):
        raise Failure(f"тег {tag} меньше предыдущего релизного тега {previous[-1]}")
    say(f"тег {tag}: формат, принадлежность main и монотонность подтверждены")
    return {"tag": tag, "previous": previous[-1] if previous else None}


def check_code() -> dict:
    """Форматирование, статический анализ и unit-тесты командами профиля."""
    prune_cache()
    commands = profile()["development"].get("commands", {})
    extra = {"CARGO_TARGET_DIR": str(target_dir("guard"))}
    done = []
    for name in ("format", "lint", "test"):
        command = commands.get(name)
        if not command:
            say(f"команда {name} не задана в профиле — пропуск")
            continue
        run(command, env_extra=extra)
        done.append(name)
    if (ROOT / "dist").is_dir():
        scan_secrets([ROOT / "dist"])
    return {"code": done}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("check", choices=["commits", "tag", "code", "all"])
    parser.add_argument("--pr", default="")
    parser.add_argument("--tag", default="")
    args = parser.parse_args()
    try:
        data = {}
        if args.check in ("commits", "all") and args.pr:
            data.update(check_commits(args.pr))
        if args.check in ("tag", "all") and args.tag:
            data.update(check_tag(args.tag))
        if args.check in ("code", "all"):
            data.update(check_code())
        report("guard", data)
        return 0
    except Failure as error:
        failure_report("guard", error)
        return 1


if __name__ == "__main__":
    sys.exit(main())
