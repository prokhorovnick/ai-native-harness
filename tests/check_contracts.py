#!/usr/bin/env python3
"""Проверка структурированных поручений и результатов; не runtime-ограничение."""
import argparse
import json
from pathlib import Path

ROUTES = {"product", "infra", "research", "harness", "office"}
ROLES = {"pm", "designer", "developer", "methodologist", "meta", "monitoring"}


def check_task(task):
    errors = []
    for field in ("id", "goal", "scope", "route", "owner", "criteria", "inputs", "output", "stop"):
        if field not in task or (field != "inputs" and not task[field]):
            errors.append(f"missing:{field}")
    if task.get("route") not in ROUTES:
        errors.append("invalid:route")
    if task.get("owner") not in ROLES:
        errors.append("invalid:owner")
    criteria = task.get("criteria")
    if not isinstance(criteria, list) or not criteria or any(not isinstance(c, str) or not c.strip() for c in criteria):
        errors.append("invalid:criteria")
    if not isinstance(task.get("inputs"), list):
        errors.append("invalid:inputs")
    if task.get("route") in {"product", "infra"} and task.get("owner") == "developer":
        design = task.get("design")
        if not isinstance(design, dict):
            errors.append("design:required")
        else:
            for field in ("path", "version", "scope", "applicability_evidence"):
                if not isinstance(design.get(field), str) or not design[field].strip():
                    errors.append(f"design:missing:{field}")
            if design.get("author") != "designer":
                errors.append("design:author")
            if design.get("unresolved") != []:
                errors.append("design:unresolved")
    return errors


def check_acceptance(task, result):
    errors = []
    if result.get("task_id") != task.get("id"):
        errors.append("result:task_id")
    verdicts = result.get("criteria", [])
    if not isinstance(verdicts, list):
        return errors + ["result:criteria"]
    expected = task.get("criteria", [])
    names = [v.get("criterion") for v in verdicts if isinstance(v, dict)]
    if len(names) != len(set(names)) or set(names) != set(expected):
        errors.append("result:coverage")
    if result.get("status") not in {"accepted", "partial", "blocked", "cancelled", "rework"}:
        errors.append("result:status")
    for item in verdicts:
        if not isinstance(item, dict):
            errors.append("result:entry")
            continue
        if item.get("verdict") not in {"passed", "failed", "unverified"}:
            errors.append("result:verdict")
        if item.get("verdict") == "passed" and not item.get("evidence"):
            errors.append("result:evidence")
        if result.get("status") == "accepted" and item.get("verdict") != "passed":
            errors.append("result:false_success")
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", type=Path)
    parser.add_argument("--result", type=Path)
    args = parser.parse_args()
    task = json.loads(args.task.read_text())
    errors = check_task(task)
    if args.result:
        errors += check_acceptance(task, json.loads(args.result.read_text()))
    print(json.dumps({"ok": not errors, "errors": errors}, ensure_ascii=False, indent=2))
    return bool(errors)


if __name__ == "__main__":
    raise SystemExit(main())
