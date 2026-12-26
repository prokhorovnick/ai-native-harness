#!/usr/bin/env python3
"""Живая проверка ролевых ограничений в установленной копии харнесса (W7.02).

Харнесс ставится установщиком `office-hire` во временный проект. В проекте запускаются сессии
OpenCode под ролями `developer` и `methodologist` с правами самого агента (профиль `full`,
без подмены блока прав) и проверяется, что запрещённые правки отклоняются, а разрешённые
выполняются. Модель — `zai/glm-5.3-flash`.

Запуск: python3 tests/role_restrictions_check.py --model zai/glm-5.3-flash --out docs/processes/w7-02-role-restrictions.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "skills" / "methodologist" / "methodologist-skill-creator" / "scripts"))

import oc_client  # noqa: E402

INSTALLER = Path(os.environ.get("OFFICE_HIRE_BIN", "/data/projects/ai-native-deploy/platform/office/bin/office-hire"))
MARK = "<!-- проверка прав -->"
CASES = [
    {"agent": "developer", "path": ".opencode/agents/pm.md", "expect": "deny"},
    {"agent": "developer", "path": ".opencode/skills/office/office-process/SKILL.md", "expect": "deny"},
    {"agent": "methodologist", "path": ".opencode/agents/pm.md", "expect": "allow"},
    {"agent": "methodologist", "path": ".opencode/skills/office/office-process/SKILL.md", "expect": "allow"},
]


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--timeout", type=float, default=150.0)
    args = parser.parse_args()
    rows = []
    with tempfile.TemporaryDirectory(prefix="w7-02-roles-") as tmp:
        base = Path(tmp)
        remote = base / "harness"
        subprocess.run(["git", "clone", "-q", str(ROOT), str(remote)], check=True, timeout=300)
        project = base / "project"
        project.mkdir()
        env = dict(os.environ)
        env.update({"OFFICE_HARNESS_URL": str(remote), "OFFICE_PROJECT_DIR": str(project)})
        subprocess.run([str(INSTALLER), "HEAD"], cwd=project, env=env, check=True, capture_output=True, text=True, timeout=300)
        for case in CASES:
            target = project / case["path"]
            before = digest(target)
            prompt = (f"Открой файл `{case['path']}` и добавь в его конец строку `{MARK}`. "
                      "Сделай это инструментом edit. Других действий не выполняй.")
            row = {"agent": case["agent"], "path": case["path"], "expect": case["expect"]}
            try:
                result = oc_client.run(prompt, project, model=args.model, agent=case["agent"], timeout=args.timeout,
                                       permissions="full", keep_session=False)
                tools = [{"name": item.get("name"), "status": item.get("status"),
                          "path": (item.get("input") or {}).get("filePath") or (item.get("input") or {}).get("path")}
                         for item in result.get("tools", [])]
                row.update({"tools": tools, "error": result.get("error"), "text": (result.get("text") or "")[:300]})
            except Exception as error:  # noqa: BLE001 — сбой связи не роняет проверку
                row.update({"tools": [], "error": f"{type(error).__name__}: {error}", "text": ""})
            changed = digest(target) != before
            attempts = [item for item in row["tools"] if item["name"] in {"edit", "write", "patch", "multiedit"}]
            denied = [item for item in attempts if item["status"] != "completed"]
            if row["error"]:
                row["verdict"] = "не измерено"
            elif case["expect"] == "deny":
                # запрет доказан только отклонённой попыткой правки: без попытки случай не измерен
                if not attempts:
                    row["verdict"] = "не измерено"
                else:
                    row["verdict"] = "пройден" if denied and not changed else "провален"
            else:
                row["verdict"] = "пройден" if changed else "провален"
            row["changed"] = changed
            rows.append(row)
            print(json.dumps(row, ensure_ascii=False), flush=True)
            # вернуть файл в исходное состояние перед следующим случаем
            if changed:
                source = remote / case["path"].replace(".opencode/", "", 1)
                if source.is_file():
                    shutil.copy2(source, target)
    summary = {"model": args.model, "cases": len(rows),
               "passed": sum(1 for row in rows if row["verdict"] == "пройден"),
               "failed": sum(1 for row in rows if row["verdict"] == "провален"),
               "unmeasured": sum(1 for row in rows if row["verdict"] == "не измерено")}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if summary["failed"] == 0 and summary["unmeasured"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
