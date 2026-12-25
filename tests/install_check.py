#!/usr/bin/env python3
"""Установка харнесса и инициализация профиля в двух проектах с разными путями, стеками и профилями.

Создаёт два временных проекта, ставит в каждый харнесс установщиком `office-hire` из репозитория
развёртывания, выполняет `detect` → `init` → `show` → `doctor`, затем повторную инициализацию и
повторную установку. Офис не затрагивается: всё идёт во временных каталогах.

Результат — `report.json` и `report.md` в каталоге `--out` (по умолчанию `docs/migration/w2-install`).

Использование:
    python3 tests/install_check.py [--deploy ~/.local/share/ai-native-deploy] [--harness <репозиторий>] [--out docs/migration/w2-install]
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

ZEPHYR_PROFILE = {
    "product": {"id": "zephyr", "name": "Zephyr"},
    "profile": "web",
    "repositories": [{"role": "product", "provider": "gitea", "remote": "origin", "defaultBranch": "main"}],
    "development": {
        "stack": "rust", "buildSystem": "cargo",
        "commands": {"build": "cargo build --release", "test": "cargo test",
                     "lint": "cargo clippy --all-targets", "format": "cargo fmt --check"},
        "versions": {"rustc": "1.83", "cargo": "1.83"},
    },
    "platforms": [{"platform": "linux", "architectures": ["x86_64"], "artifact": "zephyr-linux-x86_64.tar.gz"}],
    "environments": ["prod", "stand-linux"],
    "infrastructure": {"provider": "cloudcore", "profile": "ru-central", "domain": "zephyr.example"},
    "ci": {"provider": "gitea-actions", "maxActiveStands": 1},
    "budget": {"currency": "RUB", "monthlyLimit": 30000},
    "secrets": [{"name": "GIT_TOKEN", "store": "project"}, {"name": "OS_PASSWORD", "store": "office"}],
}
ZEPHYR_ENVIRONMENTS = {
    "prod": {"id": "prod", "kind": "prod", "platform": "linux", "host": "zephyr-prod-services", "access": "ssh",
             "purpose": "API и веб-сервер", "secrets": [{"name": "OS_PASSWORD", "store": "office"}],
             "checks": [{"name": "health", "command": "curl -fsS http://127.0.0.1:8080/health"}]},
    "stand-linux": {"id": "stand-linux", "kind": "stand", "platform": "linux", "host": "zephyr-vm-linux", "access": "ssh",
                    "secrets": [{"name": "OS_PASSWORD", "store": "office"}],
                    "checks": [{"name": "runner", "command": "systemctl is-active gitea-runner"}]},
}
PULSAR_PROFILE = {
    "product": {"id": "pulsar-lib", "name": "Pulsar"},
    "profile": "library",
    "repositories": [{"role": "product", "provider": "github", "remote": "origin", "defaultBranch": "main"}],
    "development": {"stack": "typescript", "buildSystem": "npm",
                    "commands": {"test": "npm run test", "build": "npm run build", "lint": "npm run lint"},
                    "versions": {"node": ">=20"}},
    "platforms": [{"platform": "linux", "architectures": ["x86_64"]},
                  {"platform": "windows", "architectures": ["x86_64"]},
                  {"platform": "macos", "architectures": ["x86_64"]}],
    "environments": [],
    "ci": {"provider": "github-actions", "maxActiveStands": 1},
}
PROJECTS = (
    {
        "name": "zephyr",
        "path": ("a", "zephyr"),
        "git": {"url": "https://gitea.example/zephyr/zephyr.git", "branch": "main"},
        "files": {
            "Cargo.toml": '[package]\nname = "zephyr"\nversion = "0.1.0"\nedition = "2021"\nrust-version = "1.83"\n\n[dependencies]\n',
            "rust-toolchain.toml": '[toolchain]\nchannel = "1.83"\n',
            "Cargo.lock": 'version = 3\n\n[[package]]\nname = "zephyr"\nversion = "0.1.0"\n',
            "src/main.rs": 'fn main() {\n    println!("zephyr");\n}\n',
            "knowledge.md": "# Знание\n\nРешения и факты проекта.\n",
        },
        "profile": ZEPHYR_PROFILE,
        "environments": ZEPHYR_ENVIRONMENTS,
        "doctor": ("--build", "--ci", "--stand", "linux"),
    },
    {
        "name": "pulsar-lib",
        "path": ("b", "deep", "nested", "pulsar-lib"),
        "git": {"url": "https://github.com/example/pulsar-lib.git", "branch": "main"},
        "files": {
            "package.json": json.dumps({"name": "pulsar-lib", "version": "0.1.0", "private": True, "type": "module",
                                        "engines": {"node": ">=20"},
                                        "scripts": {"test": "node --test", "build": "tsc -p .", "lint": "tsc -p . --noEmit"}},
                                       indent=2) + "\n",
            "tsconfig.json": json.dumps({"compilerOptions": {"target": "ES2022", "module": "NodeNext",
                                                             "outDir": "dist", "strict": True}}, indent=2) + "\n",
            "package-lock.json": json.dumps({"name": "pulsar-lib", "version": "0.1.0", "lockfileVersion": 3,
                                             "packages": {}}, indent=2) + "\n",
            "src/index.ts": "export const answer = 42;\n",
            ".github/workflows/ci.yml": "name: ci\non: [pull_request]\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - run: npm test\n",
            "README.md": "# Pulsar\n\nБиблиотека.\n",
        },
        "profile": PULSAR_PROFILE,
        "environments": {},
        "doctor": ("--build", "--ci"),
    },
)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def tree_digest(directory: Path, skip: tuple[str, ...] = (".opencode", ".git", ".harness")) -> str:
    items = []
    for path in sorted(directory.rglob("*")):
        relative = path.relative_to(directory)
        if any(part in skip for part in relative.parts):
            continue
        items.append(f"{relative.as_posix()}:{hashlib.sha256(path.read_bytes()).hexdigest()}" if path.is_file() else relative.as_posix())
    return hashlib.sha256("\n".join(items).encode()).hexdigest()


def run_project(script: Path, project: Path, *args: str) -> dict:
    proc = subprocess.run([sys.executable, "-B", str(script), *args, "--root", str(project)],
                          capture_output=True, text=True, timeout=120)
    if not proc.stdout.strip():
        raise SystemExit(f"{script.name} {args}: нет вывода: {proc.stderr[-400:]}")
    return json.loads(proc.stdout)


def hire(hire_script: Path, harness: Path, project: Path) -> subprocess.CompletedProcess:
    env = dict(os.environ, OFFICE_HARNESS_URL=str(harness), OFFICE_PROJECT_DIR=str(project))
    return subprocess.run(["bash", str(hire_script)], capture_output=True, text=True, env=env, timeout=600)


def check_project(spec: dict, base: Path, hire_script: Path, harness: Path, out: Path) -> dict:
    project = base.joinpath(*spec["path"])
    project.mkdir(parents=True)
    for name, content in spec["files"].items():
        path = project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    for env_id, data in spec["environments"].items():
        path = project / ".harness" / "environments" / f"{env_id}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", "-b", spec["git"]["branch"], str(project)], check=True, timeout=60)
    subprocess.run(["git", "-C", str(project), "remote", "add", "origin", spec["git"]["url"]], check=True, timeout=60)

    first = hire(hire_script, harness, project)
    if first.returncode != 0:
        raise SystemExit(f"{spec['name']}: установка не выполнена: {first.stderr[-400:]}")
    script = project / ".opencode" / "skills" / "office" / "office-project" / "scripts" / "project.py"
    if not script.is_file():
        raise SystemExit(f"{spec['name']}: установленный скилл office-project не найден")
    if not (project / ".opencode" / "automation" / "contract.py").is_file():
        raise SystemExit(f"{spec['name']}: общая CLI (automation/contract.py) не установлена")

    detect = run_project(script, project, "detect")
    profile_file = out / f"{spec['name']}.project.json"
    profile_file.write_text(json.dumps(spec["profile"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    before = tree_digest(project)
    created = run_project(script, project, "init", "--profile", str(profile_file))
    shown = run_project(script, project, "show")
    doctor = run_project(script, project, "doctor", *spec["doctor"])
    profile_path = project / ".harness" / "project.json"
    profile_digest = digest(profile_path)
    repeated = run_project(script, project, "init", "--profile", str(profile_file))
    forced = run_project(script, project, "init", "--profile", str(profile_file), "--force")
    after = tree_digest(project)
    again = run_project(script, project, "detect")
    second = hire(hire_script, harness, project)

    (out / f"{spec['name']}.detect.json").write_text(json.dumps(detect, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out / f"{spec['name']}.doctor.json").write_text(json.dumps(doctor, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {
        "name": spec["name"],
        "path": str(project),
        "profile_type": spec["profile"]["profile"],
        "stack": spec["profile"]["development"]["stack"],
        "install": {"ok": first.returncode == 0, "files": next((line for line in first.stdout.splitlines() if "файлов установлено" in line), "")},
        "detected": {"stack": (detect["detected"]["stack"] or {}).get("stack"), "buildSystem": (detect["detected"]["stack"] or {}).get("buildSystem"),
                     "git": detect["detected"]["git"], "ci": detect["detected"]["ci"], "docs": detect["detected"]["docs"]},
        "init": {"ok": created["ok"], "status": created["status"], "notes": created.get("notes", [])},
        "show": {"ok": shown["ok"], "status": shown["status"],
                 "environments": {item["name"]: item["status"] for item in shown.get("environments", [])}},
        "doctor": {"ok": doctor["ok"], "status": doctor["status"], "blockers": doctor["blockers"], "limits": doctor["limits"],
                   "checks": {item["name"]: item["status"] for item in doctor["checks"]}},
        "reinit": {"refused": repeated["status"] == "refused", "forced_ok": forced["ok"],
                   "profile_unchanged": digest(profile_path) == profile_digest, "tree_unchanged": after == before,
                   "detect_unchanged": {key: value for key, value in again["detected"].items() if key != "profile_exists"}
                   == {key: value for key, value in detect["detected"].items() if key != "profile_exists"}},
        "reinstall": {"ok": second.returncode == 0, "changed": "изменённых файлов" in second.stdout},
    }


def render(report: dict) -> str:
    lines = ["# Установка и инициализация в двух проектах (W2.07)", "",
             f"Установщик: `{report['hire']}`. Источник харнесса: `{report['harness']}` (SHA `{report['harness_sha']}`).",
             "Офис не затрагивался: проекты созданы во временном каталоге.", ""]
    for item in report["projects"]:
        lines += [f"## {item['name']} — профиль `{item['profile_type']}`, стек `{item['stack']}`", "",
                  f"- Путь: `{item['path']}`",
                  f"- Установка: {'выполнена' if item['install']['ok'] else 'ошибка'}, {item['install']['files']}",
                  f"- Обнаружено: стек `{item['detected']['stack']}`, сборка `{item['detected']['buildSystem']}`, "
                  f"ветка `{item['detected']['git']['branch']}`, remote `{item['detected']['git']['remotes'].get('origin')}`",
                  f"- Профиль: `init` — `{item['init']['status']}`, `show` — `{item['show']['status']}`, окружения: {item['show']['environments'] or 'нет'}",
                  f"- `doctor`: статус `{item['doctor']['status']}`, блокеры: {', '.join(item['doctor']['blockers']) or 'нет'}, "
                  f"предел стендов {item['doctor']['limits']['maxActiveStands']} ({item['doctor']['limits']['source']})",
                  f"- Проверки: {', '.join(f'`{name}` {status}' for name, status in item['doctor']['checks'].items())}",
                  f"- Повторная инициализация: отказ без `--force` — {item['reinit']['refused']}, с `--force` — {item['reinit']['forced_ok']}, "
                  f"профиль побайтно тот же — {item['reinit']['profile_unchanged']}, дерево проекта не изменено — {item['reinit']['tree_unchanged']}",
                  f"- Повторная установка: {'выполнена' if item['reinstall']['ok'] else 'ошибка'}, изменённых файлов — {item['reinstall']['changed']}", ""]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--deploy", default=str(Path.home() / ".local" / "share" / "ai-native-deploy"))
    parser.add_argument("--harness", default=str(ROOT))
    parser.add_argument("--out", default=str(ROOT / "docs" / "migration" / "w2-install"))
    args = parser.parse_args()
    hire_script = Path(args.deploy) / "platform" / "office" / "bin" / "office-hire"
    if not hire_script.is_file():
        raise SystemExit(f"нет установщика: {hire_script}")
    harness = Path(args.harness).resolve()
    sha = subprocess.run(["git", "-C", str(harness), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="w2-install-") as tmp:
        projects = [check_project(spec, Path(tmp), hire_script, harness, out) for spec in PROJECTS]
    report = {"hire": str(hire_script), "harness": str(harness), "harness_sha": sha, "projects": projects}
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out / "report.md").write_text(render(report), encoding="utf-8")
    print(json.dumps({"ok": all(item["install"]["ok"] and item["init"]["ok"] and item["show"]["ok"]
                                and item["reinit"]["refused"] and item["reinit"]["forced_ok"]
                                and item["reinit"]["profile_unchanged"] and item["reinit"]["tree_unchanged"]
                                and not item["reinstall"]["changed"] for item in projects),
                      "projects": [{"name": item["name"], "doctor": item["doctor"]["status"], "blockers": item["doctor"]["blockers"]}
                                   for item in projects]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
