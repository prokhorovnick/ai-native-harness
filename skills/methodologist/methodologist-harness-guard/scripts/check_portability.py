#!/usr/bin/env python3
"""Проверка переносимости поставки харнесса: проектные константы, адреса, пути и секреты.

Что ищет в `agents/`, `skills/` и `README.md`:
  * публичные IPv4-адреса (кроме зарезервированных диапазонов, публичных резолверов из документации
    и значений, похожих на номер версии);
  * домены вне списка официальных сервисов и документации — в адресах и в тексте;
  * UUID — сгенерированные идентификаторы виртуальных машин и ресурсов;
  * абсолютные пути конкретных машин и пользователей вне контракта платформы офиса и стендов;
  * адреса электронной почты;
  * значения, похожие на секреты;
  * слова-маркеры проектов из файла `--markers` (список прошлых проектов ведёт владелец харнесса).

Скрипт не знает имён прошлых проектов: они передаются файлом. Проверка текста не доказывает,
что агент следует правилам, и не ограничивает инструменты.

Границы метода: домен из двух меток с двухбуквенным доменом верхнего уровня в обычном тексте
не распознаётся (чтобы не путать его с именами файлов и свойствами в коде); такие значения
должны быть в списке маркеров. Проверка не видит смысловых зависимостей от проекта.

Использование:
    python3 check_portability.py [--root .] [--markers tests/portability-markers.txt] [--json] [--include-tests]
Код возврата 0 — ошибок нет, 1 — есть.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

TEXT_SUFFIXES = {
    ".md", ".txt", ".py", ".mjs", ".js", ".sh", ".ps1", ".json", ".yml", ".yaml", ".plist", ".xml",
    ".toml", ".conf", ".service", ".timer", ".cfg", ".ini", ".psm1", ".cmd", ".bat", ".reg", ".sql",
}
SKIP_NAMES = {"package-lock.json", "LICENSE.txt", "NOTICE.md", "requirements.txt"}
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "dist", "build"}

IPV4 = re.compile(r"(?<![\w.])(?:25[0-5]|2[0-4]\d|1?\d?\d)(?:\.(?:25[0-5]|2[0-4]\d|1?\d?\d)){3}(?![\w.])")
URL = re.compile(r"\b(?:https?|wss?|ftp|ssh)://([^\s/?#'\"`<>)]+)")
DOMAIN = re.compile(r"(?<![\w@./-])(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+([a-z]{2,24})(?![\w-])", re.I)
QUOTED_HOST = re.compile(r"['\"`]([a-z0-9](?:[a-z0-9.-]*[a-z0-9])?\.[a-z]{2,24})['\"`]", re.I)
PLACEHOLDER = re.compile(r"[^\x00-\x7f]|[<>{}…*]")
UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)
EMAIL = re.compile(r"[\w.+-]+@([a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,24})\b", re.I)
ABS_PATH = re.compile(r"(?<![\w~.])/(?:home|Users|root|data|opt|srv|mnt|Volumes)/[\w./-]+")
WIN_PATH = re.compile(r"\b[A-Z]:\\(?:ci|Users|home)\\[\w\\.-]+", re.I)
SECRET = re.compile(
    r"(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY|"
    r"(?<![A-Za-z])(?:password|passwd|token|secret|api[_-]?key)\s*[=:]\s*(?:['\"][^'\"\s]{8,}['\"]|[A-Za-z0-9_\-+/=]{16,}))",
    re.I,
)
CODE_SUFFIXES = {
    ".py", ".mjs", ".js", ".sh", ".ps1", ".psm1", ".cmd", ".bat", ".reg", ".plist", ".xml", ".json",
    ".yml", ".yaml", ".toml", ".conf", ".service", ".timer", ".cfg", ".ini", ".sql",
}
NIL_UUID = "00000000-0000-0000-0000-000000000000"
# Стандартные идентификаторы загрузчика и EFI, встречающиеся в шаблонах конфигурации.
STANDARD_UUIDS = {
    "7c436110-ab2a-4bbb-a880-fe41995c9f82", "8be4df61-93ca-11d2-aa0d-00e098032b8c",
    "4d1ede05-38c7-4a6a-9cc6-4bcca8b38c14", "4d1fda02-38c7-4a6a-9cc6-4bcca8b30102",
}

# Зарезервированные адреса и публичные резолверы, которые встречаются в документации.
ALLOWED_IPS = {"8.8.8.8", "1.1.1.1", "0.0.0.0", "255.255.255.255"}

# Официальные сервисы, документация и зоны примеров. Сравнение — по точному совпадению или суффиксу.
ALLOWED_DOMAINS = {
    "opencode.ai", "github.com", "githubusercontent.com", "gitea.com", "anthropic.com", "apache.org", "json-schema.org",
    "apple.com", "cdn-apple.com", "mzstatic.com", "aaplimg.com", "icloud.com", "w3.org", "openstack.org",
    "timeweb.cloud", "serverspace.ru", "serverspace.io", "rocketcloud.ru", "hostvds.com", "archive.org",
    "bobpony.com", "microsoft.com", "debian.org", "python.org", "pythonhosted.org", "nodejs.org",
    "npmjs.com", "docker.io", "docker.com", "letsencrypt.org", "openai.com", "googleapis.com",
    "google.com", "gstatic.com", "cloudflare.com", "pypi.org", "rust-lang.org", "golang.org", "go.dev",
    "cmake.org", "gradle.org", "maven.org", "nuget.org", "flutter.dev", "pub.dev", "swift.org", "astral.sh",
    "example.com", "example.org", "example.ru", "example.test", "example.net",
}
# Зарезервированные зоны: адреса без маршрутизации, не принадлежащие проектам.
RESERVED_TLDS = {"local", "internal", "test", "example", "invalid", "localhost", "onion", "arpa"}
# Домены верхнего уровня, которые в тексте считаются доменами. Двухбуквенные зоны здесь не используются.
STRONG_TLDS = {
    "com", "org", "net", "io", "ru", "su", "ai", "dev", "cloud", "edu", "gov", "mil", "int", "info",
    "biz", "tech", "store", "online", "site", "xyz", "top", "asia", "pro", "mobi", "moscow", "spb",
    "msk", "tatar", "name", "email", "media", "news", "digital", "studio", "design", "agency", "group",
    "team", "zone", "link", "click", "host", "press", "shop", "club", "world", "today", "live", "work",
    "life",
}
# Расширения файлов: сочетания вида `имя.расширение` доменами не считаются.
FILE_EXTENSIONS = {
    "md", "txt", "py", "mjs", "js", "ts", "sh", "ps1", "json", "yml", "yaml", "plist", "xml", "toml",
    "conf", "service", "timer", "cfg", "ini", "psm1", "cmd", "bat", "reg", "sql", "html", "css", "cpp",
    "hpp", "cc", "c", "h", "rs", "go", "java", "kt", "cs", "swift", "rb", "php", "pl", "lua", "r", "jl",
    "dart", "m", "mm", "asm", "s", "wat", "wasm", "class", "jar", "whl", "gem", "egg", "lock", "env",
    "pem", "crt", "key", "csv", "tsv", "pdf", "svg", "gif", "png", "jpg", "jpeg", "iso", "wim", "qcow2",
    "pkg", "dmg", "xip", "zip", "gz", "tar", "deb", "exe", "msi", "apk", "so", "dll", "aml", "bin",
    "efi", "kext", "mk", "mak", "make", "cmake", "gradle", "properties", "ipynb", "tex", "bib", "pyc",
    "pyi", "map", "patch", "diff", "tmp", "bak", "swp", "log", "jsonl", "in", "am", "ac", "out", "o",
    "a", "lib", "obj", "pdb", "gpg", "asc", "sig", "p12", "pfx", "jks", "ovpn", "wg", "cnf", "netrc",
    "npmrc", "rst", "adoc", "org", "app", "space", "test", "id", "name", "group", "host", "click",
    "ws", "sg", "md", "so", "sh", "rs", "to", "la", "li", "is", "it", "by", "no", "at", "be", "me",
    "us", "cc", "do", "ml", "py", "pl", "tv", "nu", "tk", "ws",
}

# Контракт платформы офиса и стендов: эти пути заданы платформой, а не проектом.
ALLOWED_PATH_PREFIXES = (
    "/home/openchamber/.config/opencode", "/home/openchamber/.config/openchamber",
    "/home/openchamber/.local/share/manage-", "/home/openchamber/.local/share/opencode",
    "/home/openchamber/.local/state/office-keys", "/home/openchamber/.agents/loops",
    "/home/openchamber/packages", "/home/openchamber/node_modules", "/home/openchamber/.bun",
    "/home/openchamber/.config/manage-", "/home/openchamber/.cache", "/home/openchamber/.env",
    "/Users/tester/", "/Users/ci/", "/home/tester/", "/home/ci/", "/var/tmp/manage-", "/run/manage-",
    "/etc/manage-", "/usr/local/sbin/manage-", "/usr/local/bin/manage-",
    "/Library/Application Support/manage-", "/Library/LaunchDaemons/com.manage-", "/opt/manage-",
    "/Volumes/macOS", "/Volumes/MACOS", "/data/local/tmp/",
)


def is_reserved_ip(value: str) -> bool:
    if value in ALLOWED_IPS:
        return True
    parts = [int(part) for part in value.split(".")]
    if parts[0] in (0, 10, 127) or parts[0] >= 224:
        return True
    if parts[0] == 192 and parts[1] == 168:
        return True
    if parts[0] == 172 and 16 <= parts[1] <= 31:
        return True
    if parts[0] == 169 and parts[1] == 254:
        return True
    if parts[0] == 203 and parts[1] == 0 and parts[2] == 113:
        return True
    if parts[0] == 198 and parts[1] in (18, 19):
        return True
    if parts[0] == 100 and 64 <= parts[1] <= 127:
        return True
    return False


def looks_like_version(value: str) -> bool:
    """Номер версии из четырёх чисел: первый компонент небольшой, остальные не больше 99."""
    parts = [int(part) for part in value.split(".")]
    return parts[0] <= 20 and all(part <= 99 for part in parts[1:])


def domain_allowed(domain: str) -> bool:
    domain = domain.lower().strip(".")
    if domain.startswith("*."):
        domain = domain[2:]
    if domain.split(".")[-1] in RESERVED_TLDS:
        return True
    return any(domain == allowed or domain.endswith("." + allowed) for allowed in ALLOWED_DOMAINS)


def path_allowed(path: str) -> bool:
    return any(path.startswith(prefix) or path == prefix.rstrip("/") for prefix in ALLOWED_PATH_PREFIXES)


def load_markers(path: Path | None) -> tuple[list[str], list[str]]:
    markers: list[str] = []
    excluded: list[str] = []
    if path and path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            value = line.strip()
            if not value or value.startswith("#"):
                continue
            if value.startswith("!"):
                excluded.append(value[1:])
            else:
                markers.append(value)
    return markers, excluded


def iter_files(root: Path, include_tests: bool) -> list[Path]:
    targets = [root / "agents", root / "skills", root / "README.md"]
    if (root / "automation").is_dir():
        targets.append(root / "automation")
    if include_tests:
        targets.append(root / "tests")
    files: list[Path] = []
    for target in targets:
        if target.is_file():
            files.append(target)
        elif target.is_dir():
            for path in sorted(target.rglob("*")):
                if not path.is_file() or path.name in SKIP_NAMES or path.suffix.lower() not in TEXT_SUFFIXES:
                    continue
                if any(part in SKIP_DIRS for part in path.relative_to(root).parts):
                    continue
                files.append(path)
    return files


def _host_finding(host: str, in_url: bool) -> tuple[str, str] | None:
    host = host.strip().rstrip(".,;:!?").lower()
    if not host or "." not in host or PLACEHOLDER.search(host) or IPV4.fullmatch(host):
        return None
    tld = host.rsplit(".", 1)[-1]
    if tld in RESERVED_TLDS:
        return None
    if not in_url and tld not in STRONG_TLDS:
        return None
    if in_url and tld in FILE_EXTENSIONS and tld not in STRONG_TLDS:
        return None
    if host.startswith("com.apple."):
        return None
    return None if domain_allowed(host) else ("domain", host)


def scan_line(line: str, markers: list[re.Pattern[str]], is_code: bool) -> list[tuple[str, str]]:
    findings: list[tuple[str, str]] = []
    url_spans: list[tuple[int, int]] = []
    for match in URL.finditer(line):
        url_spans.append(match.span())
        host = match.group(1).rsplit("@", 1)[-1].split(":", 1)[0]
        finding = _host_finding(host, in_url=True)
        if finding:
            findings.append(finding)
    for match in IPV4.finditer(line):
        value = match.group(0)
        if not is_reserved_ip(value) and not looks_like_version(value):
            findings.append(("public_ip", value))
    if is_code:
        for match in QUOTED_HOST.finditer(line):
            finding = _host_finding(match.group(1), in_url=False)
            if finding:
                findings.append(finding)
    else:
        for match in DOMAIN.finditer(line):
            if any(start <= match.start() < end for start, end in url_spans):
                continue
            finding = _host_finding(match.group(0), in_url=False)
            if finding:
                findings.append(finding)
    for match in UUID.finditer(line):
        value = match.group(0)
        if value.lower() != NIL_UUID and value.lower() not in STANDARD_UUIDS:
            findings.append(("uuid", value))
    for match in EMAIL.finditer(line):
        if not domain_allowed(match.group(1)):
            findings.append(("email", match.group(0)))
    for match in ABS_PATH.finditer(line):
        if not path_allowed(match.group(0)):
            findings.append(("abs_path", match.group(0)))
    for match in WIN_PATH.finditer(line):
        if not match.group(0).lower().startswith("c:\\programdata\\manage-"):
            findings.append(("win_path", match.group(0)))
    secret = SECRET.search(line)
    if secret:
        findings.append(("secret", secret.group(0)[:40]))
    for pattern in markers:
        match = pattern.search(line)
        if match:
            findings.append(("project_marker", match.group(0)))
    return findings


def check(root: Path, markers_path: Path | None, include_tests: bool) -> tuple[list[dict], dict]:
    markers, excluded = load_markers(markers_path)
    patterns = [re.compile(rf"(?<![A-Za-z0-9]){re.escape(marker)}(?![A-Za-z0-9])", re.I) for marker in markers]
    errors: list[dict] = []
    files = iter_files(root, include_tests)
    for path in files:
        rel = str(path.relative_to(root))
        if any(Path(rel).match(pattern) or rel == pattern for pattern in excluded):
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for number, line in enumerate(text.splitlines(), start=1):
            for rule, value in scan_line(line, patterns, path.suffix.lower() in CODE_SUFFIXES):
                errors.append({"file": rel, "line": number, "rule": rule, "value": value[:80]})
    info = {"files": len(files), "markers": len(markers), "excluded": excluded}
    return errors, info


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", default=".", help="корень репозитория харнесса")
    parser.add_argument("--markers", default=None, help="файл со списком маркеров прошлых проектов")
    parser.add_argument("--include-tests", action="store_true", help="проверять также каталог tests")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    root = Path(args.root).resolve()
    markers_path = Path(args.markers).resolve() if args.markers else None
    errors, info = check(root, markers_path, args.include_tests)
    if args.json:
        print(json.dumps({"ok": not errors, "errors": errors, **info}, ensure_ascii=False, indent=2))
    else:
        for error in errors[:200]:
            print(f"{error['file']}:{error['line']}: {error['rule']}: {error['value']}")
        if errors:
            print(f"FAIL: нарушений {len(errors)} в {info['files']} файлах")
        else:
            print(f"OK: переносимость в порядке ({info['files']} файлов, маркеров {info['markers']})")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
