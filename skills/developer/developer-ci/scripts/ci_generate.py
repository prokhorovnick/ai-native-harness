#!/usr/bin/env python3
"""Генератор конвейера Gitea Actions по профилю проекта: workflow и вспомогательные скрипты.

    python3 ci_generate.py generate --repo <каталог продукта> [--profile <файл>] [--check]
    python3 ci_generate.py validate --repo <каталог продукта>

Профиль — `.harness/project.json` (схема office-project). Продуктовые имена, которых нет в профиле
(бинарники, параметры smoke, пакет Android, bundle iOS), берутся из `ci/product.json` продукта.
Сгенерированные файлы не правятся вручную: после изменения профиля генерация повторяется.
"""
import argparse
import json
import re
import sys
from pathlib import Path

TEMPLATES = Path(__file__).resolve().parent / "ci_templates"
SCRIPTS = ("common.py", "guard.py", "desktop.py", "android.py", "ios.py", "release.py")
PLATFORMS = ("linux", "windows", "macos", "android", "ios")
ARCHITECTURES = {
    "linux": {"x86_64", "aarch64"},
    "windows": {"x86_64", "aarch64"},
    "macos": {"x86_64", "aarch64"},
    "android": {"aarch64", "x86_64", "armv7"},
    "ios": {"x86_64", "aarch64"},
}
# Хост сборки отличается от платформы продукта: Android собирается на Linux-стенде, iOS — на macOS.
HOSTS = {"linux": "ci-linux", "windows": "ci-windows", "macos": "ci-macos", "android": "ci-linux", "ios": "ci-macos"}
ENVIRONMENTS = {"ci-linux": "stand-linux", "ci-windows": "stand-windows", "ci-macos": "stand-macos"}
DESKTOP = {"linux", "windows", "macos"}
EXTENSIONS = {"linux": "tar.gz", "macos": "tar.gz", "windows": "zip", "android": "apk", "ios": "zip"}
HEADER = ("# Сгенерировано developer-ci/scripts/ci_generate.py по профилю .harness/project.json.\n"
          "# Не править вручную: после изменения профиля повторить генерацию.\n")
CHECKOUT = {
    "bash": """set -euo pipefail
curl -fsSL -H "Authorization: token $GITHUB_TOKEN" "$GITHUB_SERVER_URL/api/v1/repos/$GITHUB_REPOSITORY/archive/$GITHUB_SHA.tar.gz" | tar xz --strip-components=1
""",
    "powershell": """$ErrorActionPreference = 'Stop'
$url = "$env:GITHUB_SERVER_URL/api/v1/repos/$env:GITHUB_REPOSITORY/archive/$env:GITHUB_SHA.tar.gz"
Invoke-WebRequest -UseBasicParsing -Headers @{ Authorization = "token $env:GITHUB_TOKEN" } -Uri $url -OutFile repo.tar.gz
tar -xzf repo.tar.gz --strip-components=1
Remove-Item repo.tar.gz
""",
}


def actions() -> dict:
    return json.loads((TEMPLATES / "actions.json").read_text(encoding="utf-8"))


def python_command(host: str) -> str:
    return "python" if host == "ci-windows" else "python3"


def render_job(job_id: str, name: str, host: str, timeout: int, steps: list[dict], needs: list[str] | None = None) -> str:
    shell = "powershell" if host == "ci-windows" else "bash"
    lines = [f"  {job_id}:", f"    name: {name}", f"    runs-on: {host}", f"    timeout-minutes: {timeout}",
             "    env:", "      GITHUB_TOKEN: ${{ github.token }}"]
    if needs:
        lines.append("    needs: [" + ", ".join(needs) + "]")
    lines.append("    steps:")
    for step in steps:
        lines.append(f"      - name: {step['name']}")
        if "uses" in step:
            lines.append(f"        uses: {step['uses']}")
            lines.append("        with:")
            for key, value in step["with"].items():
                if isinstance(value, list):
                    lines.append(f"          {key}: |")
                    lines += [f"            {item}" for item in value]
                else:
                    lines.append(f"          {key}: {value}")
        else:
            lines.append(f"        shell: {shell}")
            lines.append("        run: |")
            lines += [f"          {line}" if line else "" for line in step["run"].rstrip("\n").split("\n")]
    return "\n".join(lines) + "\n"


def build_jobs(profile: dict, release: bool) -> list[str]:
    pins = actions()
    guard = (f"{python_command('ci-linux')} scripts/ci/guard.py all --tag $GITHUB_REF_NAME" if release
             else f"{python_command('ci-linux')} scripts/ci/guard.py all --pr ${{{{ github.event.pull_request.number }}}}")
    jobs = [render_job("guard", "guard", "ci-linux", 30,
                       [{"name": "checkout", "run": CHECKOUT["bash"]}, {"name": "gates", "run": guard}])]
    ids = ["guard"]
    for entry in profile["platforms"]:
        platform_name = entry["platform"]
        host = HOSTS[platform_name]
        script = f"desktop.py --platform {platform_name}" if platform_name in DESKTOP else f"{platform_name}.py"
        kind = "release" if release else "check"
        steps = [
            {"name": "checkout", "run": CHECKOUT["powershell" if host == "ci-windows" else "bash"]},
            {"name": "build, package, smoke", "run": f"{python_command(host)} scripts/ci/{script}"},
            {"name": "upload", "uses": f"{pins['upload']['repo']}@{pins['upload']['sha']}",
             "with": {"name": f"{kind}-{platform_name}",
                      "path": [f"dist/{platform_name}", f"dist/*-{platform_name}-*.{EXTENSIONS[platform_name]}"],
                      "if-no-files-found": "error",
                      "retention-days": 30 if release else 7}},
        ]
        job_id = f"build-{platform_name}"
        jobs.append(render_job(job_id, platform_name, host, 90 if platform_name in ("android", "ios") else 60, steps))
        ids.append(job_id)
    if release:
        steps = [
            {"name": "checkout", "run": CHECKOUT["bash"]},
            {"name": "download", "uses": f"{pins['download']['repo']}@{pins['download']['sha']}",
             "with": {"path": "dist/all", "pattern": "release-*"}},
            {"name": "publish", "run": f"{python_command('ci-linux')} scripts/ci/release.py publish --tag $GITHUB_REF_NAME --dir dist/all"},
            {"name": "verify", "run": f"{python_command('ci-linux')} scripts/ci/release.py verify --tag $GITHUB_REF_NAME"},
        ]
        jobs.append(render_job("publish", "publish", "ci-linux", 30, steps, needs=ids))
    return jobs


def workflow(name: str, trigger: str, group: str, jobs: list[str]) -> str:
    return (HEADER + f"name: {name}\n\non:\n{trigger}\n\nconcurrency:\n  group: {group}\n  cancel-in-progress: true\n\n"
            "jobs:\n" + "\n".join(jobs))


def expected_files(profile: dict) -> dict[str, str]:
    files = {
        ".gitea/workflows/ci.yml": workflow("ci-check", "  pull_request:\n    branches: [main]", "ci-check-${{ github.ref }}",
                                            build_jobs(profile, release=False)),
        ".gitea/workflows/release.yml": workflow("ci-release", "  push:\n    tags: ['v*']", "ci-release-${{ github.ref }}",
                                                 build_jobs(profile, release=True)),
    }
    for name in SCRIPTS:
        files[f"scripts/ci/{name}"] = (TEMPLATES / name).read_text(encoding="utf-8")
    return files


def validate_profile(profile: dict, product: dict) -> list[str]:
    errors = []
    if not (profile.get("product") or {}).get("id"):
        errors.append("в профиле не задан product.id")
    if (profile.get("ci") or {}).get("provider") != "gitea-actions":
        errors.append("ci.provider должен быть gitea-actions")
    environments = set(profile.get("environments") or [])
    platforms = profile.get("platforms") or []
    if not platforms:
        errors.append("в профиле нет платформ")
    seen = set()
    for entry in platforms:
        name = entry.get("platform")
        if name not in PLATFORMS:
            errors.append(f"недопустимая платформа {name!r}")
            continue
        if name in seen:
            errors.append(f"платформа {name} указана дважды")
        seen.add(name)
        architectures = entry.get("architectures") or []
        if not architectures:
            errors.append(f"{name}: не заданы архитектуры — матрица релиза пуста")
        unknown = sorted(set(architectures) - ARCHITECTURES[name])
        if unknown:
            errors.append(f"{name}: недопустимые архитектуры {unknown}")
        host = HOSTS[name]
        if ENVIRONMENTS[host] not in environments:
            errors.append(f"{name}: нужен раннер {host}, окружение {ENVIRONMENTS[host]} в профиле не объявлено")
        if not entry.get("artifact") and not (product.get("artifacts") or {}).get(name):
            errors.append(f"{name}: не задано имя артефакта (platforms[].artifact или ci/product.json)")
    if ENVIRONMENTS["ci-linux"] not in environments:
        errors.append("нет раннера ci-linux для заданий guard и publish (окружение stand-linux не объявлено)")
    commands = (profile.get("development") or {}).get("commands") or {}
    for name in ("build", "test"):
        if not commands.get(name):
            errors.append(f"development.commands.{name} не задана")
    return errors


def parse_jobs(text: str) -> dict:
    jobs, current, in_jobs = {}, None, False
    for line in text.splitlines():
        if line == "jobs:":
            in_jobs = True
            continue
        if not in_jobs:
            continue
        match = re.match(r"^  ([A-Za-z0-9_-]+):\s*$", line)
        if match:
            current = match.group(1)
            jobs[current] = {"runs-on": "", "needs": []}
            continue
        if current is None:
            continue
        match = re.match(r"^    runs-on:\s*(\S+)\s*$", line)
        if match:
            jobs[current]["runs-on"] = match.group(1)
        match = re.match(r"^    needs:\s*\[(.*)\]\s*$", line)
        if match:
            jobs[current]["needs"] = [item.strip() for item in match.group(1).split(",") if item.strip()]
    return jobs


def validate_repo(repo: Path, profile: dict, files: dict[str, str]) -> list[str]:
    errors = []
    for relative, content in files.items():
        path = repo / relative
        if not path.is_file():
            errors.append(f"нет файла {relative}")
        elif path.read_text(encoding="utf-8") != content:
            errors.append(f"файл {relative} не соответствует генерации по профилю")
    if errors:
        return errors
    platforms = [entry["platform"] for entry in profile["platforms"]]
    runners = {HOSTS[name] for name in platforms} | {"ci-linux"}
    for workflow_name, release in (("ci.yml", False), ("release.yml", True)):
        jobs = parse_jobs((repo / ".gitea" / "workflows" / workflow_name).read_text(encoding="utf-8"))
        expected = {"guard"} | {f"build-{name}" for name in platforms} | ({"publish"} if release else set())
        if set(jobs) != expected:
            errors.append(f"{workflow_name}: задания {sorted(jobs)} не совпадают с матрицей {sorted(expected)}")
            continue
        for job_id, job in jobs.items():
            if job["runs-on"] not in runners:
                errors.append(f"{workflow_name}: задание {job_id} выполняется на неизвестном раннере {job['runs-on']}")
        if jobs["guard"]["runs-on"] != "ci-linux":
            errors.append(f"{workflow_name}: guard должен выполняться на ci-linux")
        for name in platforms:
            if jobs[f"build-{name}"]["runs-on"] != HOSTS[name]:
                errors.append(f"{workflow_name}: {name} собирается на {jobs[f'build-{name}']['runs-on']}, а не на {HOSTS[name]}")
        if release:
            if jobs["publish"]["runs-on"] != "ci-linux":
                errors.append("release.yml: publish должен выполняться на ci-linux")
            if set(jobs["publish"]["needs"]) != set(jobs) - {"publish"}:
                errors.append("release.yml: publish должен зависеть от guard и всех платформ")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["generate", "validate"])
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--check", action="store_true", help="не писать файлы, а сообщить о расхождениях")
    args = parser.parse_args()
    repo = args.repo.resolve()
    profile = json.loads((args.profile or repo / ".harness" / "project.json").read_text(encoding="utf-8"))
    product_path = repo / "ci" / "product.json"
    product = json.loads(product_path.read_text(encoding="utf-8")) if product_path.is_file() else {}
    errors = validate_profile(profile, product)
    if errors:
        for item in errors:
            print(f"ОШИБКА: {item}", file=sys.stderr)
        return 2
    files = expected_files(profile)
    if args.command == "validate":
        problems = validate_repo(repo, profile, files)
        for item in problems:
            print(f"ОШИБКА: {item}", file=sys.stderr)
        print(json.dumps({"ok": not problems, "problems": problems}, ensure_ascii=False))
        return 0 if not problems else 2
    changed = []
    for relative, content in files.items():
        path = repo / relative
        if path.is_file() and path.read_text(encoding="utf-8") == content:
            continue
        changed.append(relative)
        if not args.check:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
    print(json.dumps({"changed": changed, "check": args.check}, ensure_ascii=False))
    return 1 if (args.check and changed) else 0


if __name__ == "__main__":
    sys.exit(main())
