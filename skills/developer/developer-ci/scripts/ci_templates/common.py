#!/usr/bin/env python3
"""Общие функции скриптов CI продукта: профиль, команды, кэш, отчёт, API Gitea.

Скрипты копируются генератором `developer-ci/scripts/ci_generate.py` в `scripts/ci/` продукта
и работают без харнесса: нужен только Python 3 стандартной библиотеки.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform as host
import re
import shlex
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROFILE = ROOT / ".harness" / "project.json"
PRODUCT = ROOT / "ci" / "product.json"
SECRET_PATTERNS = (
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    r"\bgh[pousr]_[A-Za-z0-9]{20,}",
    r"\bgitea_[A-Za-z0-9]{20,}",
    r"x-access-token:[^@\s]+@",
)


# Журнал задания читается как UTF-8: консоль Windows по умолчанию использует другую кодировку,
# и сообщения на русском языке вызывали UnicodeEncodeError.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass


class Failure(Exception):
    """Проверка не пройдена."""


class EnvironmentFailure(Failure):
    """Сбой стенда или окружения: инструмента нет, устройство недоступно."""


class AccessFailure(Failure):
    """Нет доступа: токен отклонён или недостаточно прав."""


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def is_windows() -> bool:
    return host.system().lower().startswith("win")


def exe(name: str) -> str:
    return f"{name}.exe" if is_windows() else name


def say(message: str) -> None:
    print(f"[ci] {message}", flush=True)


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def profile() -> dict:
    return load_json(PROFILE)


def product() -> dict:
    return load_json(PRODUCT) if PRODUCT.is_file() else {}


def run(command, *, cwd=None, env_extra=None, capture=False, timeout=None):
    """Запустить команду списком аргументов; при ненулевом коде — Failure."""
    args = shlex.split(command) if isinstance(command, str) else [str(item) for item in command]
    say("$ " + " ".join(args))
    environment = dict(os.environ)
    environment.update(env_extra or {})
    result = subprocess.run(args, cwd=cwd or ROOT, env=environment, text=True, encoding="utf-8", errors="replace",
                            capture_output=capture, timeout=timeout)
    if result.returncode != 0:
        tail = ((result.stdout or "") + (result.stderr or ""))[-2000:] if capture else ""
        raise Failure(f"команда завершилась с кодом {result.returncode}: {' '.join(args)}\n{tail}")
    return result


def slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", text).strip("-") or "repo"


def scope() -> str:
    """Область кэша: у pull request своя, у main и тегов — общая."""
    if env("GITHUB_EVENT_NAME") == "pull_request":
        match = re.search(r"refs/pull/(\d+)/", env("GITHUB_REF"))
        return f"pr-{match.group(1)}" if match else "pr"
    return "main"


def cache_root() -> Path:
    base = env("CI_CACHE_DIR") or str(Path.home() / ".cache" / "ci")
    return Path(base) / slug(env("GITHUB_REPOSITORY", "repo")) / scope()


def target_dir(name: str) -> Path:
    path = cache_root() / "target" / name
    path.mkdir(parents=True, exist_ok=True)
    return path


def prune_cache(max_age_days: int = 14) -> None:
    """Удалить области кэша, к которым не обращались дольше max_age_days (только из main)."""
    base = cache_root().parent
    if scope() != "main" or not base.is_dir():
        return
    limit = time.time() - max_age_days * 86400
    for item in base.iterdir():
        try:
            if item.is_dir() and item.stat().st_mtime < limit:
                shutil.rmtree(item, ignore_errors=True)
                say(f"кэш удалён: {item.name}")
        except OSError:
            continue


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def semver(tag: str):
    match = re.fullmatch(r"v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)", tag)
    return tuple(int(part) for part in match.groups()) if match else None


def version() -> str:
    """Версия из тега релиза; для проверочных прогонов — 0.0.0."""
    ref = env("GITHUB_REF_NAME")
    return ref[1:] if semver(ref) else "0.0.0"


def kind() -> str:
    return "release" if semver(env("GITHUB_REF_NAME")) else "check"


def platform_entry(name: str) -> dict:
    entry = next((item for item in profile()["platforms"] if item["platform"] == name), None)
    if not entry:
        raise Failure(f"платформа {name} не входит в матрицу профиля")
    return entry


def artifact_base(platform_name: str, arch: str) -> str:
    """Имя артефакта из профиля или ci/product.json без версии и вида."""
    entry = platform_entry(platform_name)
    names = product().get("artifacts", {}).get(platform_name, {})
    base = names.get(arch) or entry.get("artifact")
    if not base:
        raise Failure(f"для платформы {platform_name} не задано имя артефакта")
    return base


def artifact_name(platform_name: str, arch: str, tag: str | None = None) -> str:
    """<артефакт без расширения>-v<версия>-<вид>.<расширение>; вид — check или release."""
    if tag is not None:
        if not semver(tag):
            raise Failure(f"тег {tag} не соответствует формату vMAJOR.MINOR.PATCH")
        ver, kind_of = tag[1:], "release"
    else:
        ver, kind_of = version(), kind()
    base = artifact_base(platform_name, arch)
    stem, extension = base, ""
    for compound in (".tar.gz", ".tar.xz", ".tar.bz2", ".app.zip"):
        if base.endswith(compound):
            stem, extension = base[: -len(compound)], compound[1:]
            break
    else:
        head, dot, tail = base.rpartition(".")
        if dot:
            stem, extension = head, tail
    suffix = f"-v{ver}-{kind_of}"
    return f"{stem}{suffix}.{extension}" if extension else f"{stem}{suffix}"


def toolchain_versions() -> dict:
    result = {}
    for name, command in (("rustc", "rustc --version"), ("cargo", "cargo --version"),
                          ("node", "node --version"), ("git", "git --version")):
        try:
            result[name] = subprocess.run(shlex.split(command), capture_output=True, text=True, encoding="utf-8",
                                          errors="replace", timeout=60).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            continue
    return result


def make_manifest(app: str, platform_name: str, arch: str, files: list[Path], base: Path, artifact: str) -> dict:
    return {
        "app": app,
        "version": version(),
        "kind": kind(),
        "commit": env("GITHUB_SHA"),
        "tag": env("GITHUB_REF_NAME") if kind() == "release" else None,
        "platform": platform_name,
        "arch": arch,
        "artifact": artifact,
        "toolchain": toolchain_versions(),
        "signed": False,
        "files": [{"path": item.relative_to(base).as_posix(), "sha256": sha256_file(item)} for item in sorted(files)],
    }


def write_checksums(base: Path, files: list[Path]) -> None:
    lines = [f"{sha256_file(item)}  {item.relative_to(base).as_posix()}\n" for item in sorted(files)]
    (base / "SHA256SUMS").write_text("".join(lines), encoding="utf-8")


def scan_secrets(paths) -> None:
    """Проверка П6: в артефактах нет приватных ключей и токенов."""
    for path in paths:
        candidates = [path] if path.is_file() else [item for item in path.rglob("*") if item.is_file()]
        for item in candidates:
            try:
                if item.stat().st_size > 4_000_000:
                    continue
                text = item.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            for pattern in SECRET_PATTERNS:
                if re.search(pattern, text):
                    raise Failure(f"в артефакте {item.name} найден секрет по шаблону {pattern}")


def report(job: str, data: dict) -> None:
    """Машинно-читаемый отчёт в журнале задания: строка CI-REPORT <json>."""
    payload = {"job": job, "status": data.pop("status", "passed"), **data}
    print("CI-REPORT " + json.dumps(payload, ensure_ascii=False), flush=True)


def failure_report(job: str, error: Failure) -> None:
    """Отчёт о провале с категорией: code, environment или access."""
    if isinstance(error, EnvironmentFailure):
        category = "environment"
    elif isinstance(error, AccessFailure):
        category = "access"
    else:
        category = "code"
    say(f"ПРОВАЛ: {error}")
    report(job, {"status": "failed", "category": category, "error": str(error)[:500]})


def repo() -> str:
    value = env("GITHUB_REPOSITORY")
    if not value:
        raise Failure("не задан GITHUB_REPOSITORY")
    return value


def api(method: str, path: str, *, token: str | None = None, data=None, raw: bool = False):
    base = env("GITHUB_SERVER_URL", "http://localhost:3000").rstrip("/") + "/api/v1"
    token = token or env("RELEASE_TOKEN") or env("GITHUB_TOKEN")
    request = urllib.request.Request(base + path, data=json.dumps(data).encode() if data is not None else None, method=method)
    request.add_header("Accept", "application/octet-stream" if raw else "application/json")
    if token:
        request.add_header("Authorization", "token " + token)
    if data is not None:
        request.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            body = response.read()
            return body if raw else json.loads(body.decode() or "null")
    except urllib.error.HTTPError as error:
        detail = error.read().decode()[:300]
        kind = AccessFailure if error.code in (401, 403) else Failure
        raise kind(f"API {method} {path} -> HTTP {error.code}: {detail}") from None


def upload_asset(release_id: int, name: str, path: Path) -> None:
    base = env("GITHUB_SERVER_URL", "http://localhost:3000").rstrip("/")
    token = env("RELEASE_TOKEN") or env("GITHUB_TOKEN")
    boundary = "ci-boundary-7f3a9c"
    body = b"".join([
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"attachment\"; filename=\"{name}\"\r\n"
        "Content-Type: application/octet-stream\r\n\r\n".encode(),
        path.read_bytes(),
        f"\r\n--{boundary}--\r\n".encode(),
    ])
    request = urllib.request.Request(
        f"{base}/api/v1/repos/{repo()}/releases/{release_id}/assets?name={urllib.parse.quote(name)}",
        data=body, method="POST")
    request.add_header("Authorization", "token " + token)
    request.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
    try:
        with urllib.request.urlopen(request, timeout=600) as response:
            response.read()
    except urllib.error.HTTPError as error:
        raise Failure(f"загрузка {name} -> HTTP {error.code}: {error.read().decode()[:300]}") from None
