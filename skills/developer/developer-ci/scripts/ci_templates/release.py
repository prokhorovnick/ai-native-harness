#!/usr/bin/env python3
"""Релиз: plan, check, notes, publish, verify, fetch и rollback потребителя."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
import tarfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

# Каталог скрипта в путях импорта: встраиваемый Python на Windows не добавляет его сам.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import (Failure, api, artifact_name, env, platform_entry, profile, repo, report, run, say, scan_secrets,
                    semver, sha256_file, upload_asset)

SECTIONS = (("feat", "Новое"), ("fix", "Исправления"), ("perf", "Производительность"), ("refactor", "Рефакторинг"),
            ("docs", "Документация"), ("chore", "Служебное"), ("ci", "Служебное"), ("build", "Служебное"),
            ("test", "Служебное"), ("style", "Служебное"), ("revert", "Прочее"))
CONVENTIONAL = re.compile(r"^(?P<type>[a-z]+)(\([^)]+\))?!?: (?P<subject>.+)$")


def release_tags() -> list[str]:
    tags, page = [], 1
    while True:
        batch = api("GET", f"/repos/{repo()}/tags?limit=50&page={page}")
        if not batch:
            break
        tags.extend(item["name"] for item in batch if semver(item["name"]))
        page += 1
    return tags


def previous_tag(tag: str) -> str | None:
    tags = [item for item in release_tags() if semver(item) < semver(tag)]
    return max(tags, key=semver) if tags else None


def commits_between(previous: str | None, tag: str) -> list[dict]:
    if previous:
        commits = api("GET", f"/repos/{repo()}/compare/{previous}...{tag}").get("commits") or []
    else:
        commits, page = [], 1
        while True:
            batch = api("GET", f"/repos/{repo()}/commits?sha={tag}&limit=50&page={page}")
            if not batch:
                break
            commits.extend(batch)
            page += 1
    result = []
    for item in commits:
        if len(item.get("parents") or []) > 1:
            continue  # merge-коммиты исключаются
        result.append({"sha": item["sha"], "subject": item["commit"]["message"].splitlines()[0]})
    return result


def notes(tag: str) -> str:
    previous = previous_tag(tag)
    lines = [f"## {tag}", "", f"Изменения с {previous}." if previous else "Первый релиз: вся история до тега.", ""]
    grouped, other = {}, []
    for item in commits_between(previous, tag):
        match = CONVENTIONAL.match(item["subject"])
        title = dict(SECTIONS).get(match.group("type")) if match else None
        if title:
            grouped.setdefault(title, []).append(item)
        else:
            other.append(item)
    order = []
    for _, title in SECTIONS:
        if title not in order:
            order.append(title)
    for title in order:
        items = grouped.get(title)
        if not items:
            continue
        lines.append(f"### {title}")
        lines += [f"- {item['subject']} ({item['sha'][:8]})" for item in items]
        lines.append("")
    if other:
        say("предупреждение: есть коммиты без Conventional Commits — они попали в «Прочее»")
        lines.append("### Прочее")
        lines += [f"- {item['subject']} ({item['sha'][:8]})" for item in other]
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def expected_artifacts(tag: str) -> list[tuple[str, str, str]]:
    """Ожидаемые артефакты релиза: (платформа, архитектура, имя файла) — по первой архитектуре платформы."""
    return [(entry["platform"], entry["architectures"][0], artifact_name(entry["platform"], entry["architectures"][0], tag))
            for entry in profile()["platforms"]]


def tag_info(tag: str) -> dict:
    ref = api("GET", f"/repos/{repo()}/git/refs/tags/{tag}")
    if isinstance(ref, list):
        # Gitea отдаёт список ссылок: берётся точное совпадение с тегом.
        ref = next((item for item in ref if item.get("ref") == f"refs/tags/{tag}"), None)
        if ref is None:
            raise Failure(f"тег {tag} не найден")
    obj = ref["object"]
    if obj.get("type") == "tag":
        annotated = api("GET", f"/repos/{repo()}/git/tags/{obj['sha']}")
        return {"commit": annotated["object"]["sha"], "annotated": True}
    return {"commit": obj["sha"], "annotated": False}


def check(tag: str) -> dict:
    if not semver(tag):
        raise Failure(f"тег {tag} не соответствует формату vMAJOR.MINOR.PATCH")
    info = tag_info(tag)
    if not info["annotated"]:
        raise Failure(f"тег {tag} не аннотированный")
    compare = api("GET", f"/repos/{repo()}/compare/main...{info['commit']}")
    if compare.get("ahead_by"):
        raise Failure(f"коммит тега {tag} не принадлежит main (ahead_by={compare.get('ahead_by')})")
    tags = sorted(release_tags(), key=semver)
    latest = tags[-1] if tags else None
    if latest and semver(tag) < semver(latest):
        raise Failure(f"тег {tag} меньше последнего релизного тега {latest}")
    return {"tag": tag, "commit": info["commit"], "previous": previous_tag(tag)}


def plan(tag: str) -> dict:
    if not semver(tag):
        raise Failure(f"тег {tag} не соответствует формату vMAJOR.MINOR.PATCH")
    return {"tag": tag, "previous": previous_tag(tag),
            "artifacts": [name for _, _, name in expected_artifacts(tag)], "notes": notes(tag)}


def find_release(tag: str) -> dict | None:
    try:
        return api("GET", f"/repos/{repo()}/releases/tags/{tag}")
    except Failure as error:
        if "HTTP 404" in str(error):
            return None
        raise


def asset_bytes(release_id: int, asset_id: int) -> bytes:
    """Содержимое вложения: API отдаёт по идентификатору только метаданные, файл — по browser_download_url."""
    asset = api("GET", f"/repos/{repo()}/releases/{release_id}/assets/{asset_id}")
    url = asset.get("browser_download_url") if isinstance(asset, dict) else ""
    if not url:
        raise Failure(f"у вложения {asset_id} нет browser_download_url")
    token = env("RELEASE_TOKEN") or env("GITHUB_TOKEN")
    request = urllib.request.Request(url, headers={"Authorization": f"token {token}", "Accept": "application/octet-stream"})
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            return response.read()
    except urllib.error.HTTPError as error:
        raise Failure(f"скачивание вложения {asset_id} -> HTTP {error.code}") from None


def publish(tag: str, directory: Path) -> dict:
    info = check(tag)
    expected = expected_artifacts(tag)
    manifests = {}
    for item in directory.rglob("manifest.json"):
        data = json.loads(item.read_text(encoding="utf-8"))
        if data.get("kind") == "release" and data.get("tag") == tag:
            manifests[data["artifact"]] = (item, data)
    missing = [name for _, _, name in expected if name not in manifests]
    if missing:
        raise Failure(f"нет артефактов релиза: {missing}")
    # Архив артефакта лежит рядом с каталогом платформы (dist/<архив>, dist/<платформа>/manifest.json),
    # а у iOS манифест — внутри .app: файл ищется по имени во всём каталоге скачанных артефактов.
    available = {item.name: item for item in directory.rglob("*") if item.is_file()}
    assets = []
    for platform_name, arch, name in expected:
        manifest_path, data = manifests[name]
        base = manifest_path.parent
        found = available.get(name)
        if not found:
            raise Failure(f"нет файла артефакта {name}")
        if data.get("signed") is not False:
            raise Failure(f"{name}: manifest должен содержать signed: false")
        if data.get("commit") != info["commit"]:
            raise Failure(f"{name}: коммит в manifest не совпадает с тегом")
        sums = {}
        for line in (base / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
            digest, _, relative = line.partition("  ")
            sums[relative] = digest
        for entry in data.get("files", []):
            target = (base / entry["path"]).resolve()
            if sums.get(entry["path"]) != entry["sha256"] or not target.is_file() or sha256_file(target) != entry["sha256"]:
                raise Failure(f"{name}: файл {entry['path']} не проходит проверку manifest и SHA256SUMS")
        assets.append((name, found))
        assets.append((f"manifest-{platform_name}-{arch}.json", manifest_path))
    scan_secrets([path for _, path in assets])
    sums_path = directory / "SHA256SUMS.release"
    sums_path.write_text("".join(f"{sha256_file(path)}  {name}\n" for name, path in sorted(assets)), encoding="utf-8")
    body = notes(tag)
    release = find_release(tag)
    if release:
        release = api("PATCH", f"/repos/{repo()}/releases/{release['id']}",
                      data={"name": tag, "body": body, "draft": False, "prerelease": False})
        for asset in release.get("assets", []):
            api("DELETE", f"/repos/{repo()}/releases/{release['id']}/assets/{asset['id']}")
    else:
        release = api("POST", f"/repos/{repo()}/releases",
                      data={"tag_name": tag, "target_commitish": "main", "name": tag, "body": body,
                            "draft": False, "prerelease": False})
    names = [name for name, _ in assets] + ["SHA256SUMS"]
    for name, path in [*assets, ("SHA256SUMS", sums_path)]:
        upload_asset(release["id"], name, path)
    return {"tag": tag, "release": release["id"], "assets": names}


def verify(tag: str) -> dict:
    info = check(tag)
    release = find_release(tag)
    if not release:
        raise Failure(f"нет релиза {tag}")
    assets = {item["name"]: item for item in release.get("assets", [])}
    expected = [name for _, _, name in expected_artifacts(tag)]
    manifests = [name for name in assets if name.startswith("manifest-")]
    missing = [name for name in expected + ["SHA256SUMS"] if name not in assets]
    if missing:
        raise Failure(f"в релизе нет вложений: {missing}")
    if len(assets) != len(expected) + len(manifests) + 1:
        raise Failure("в релизе есть лишние или дублирующиеся вложения")
    sums = {}
    for line in asset_bytes(release["id"], assets["SHA256SUMS"]["id"]).decode().splitlines():
        digest, _, name = line.partition("  ")
        sums[name] = digest
    for name in expected:
        content = asset_bytes(release["id"], assets[name]["id"])
        if hashlib.sha256(content).hexdigest() != sums.get(name):
            raise Failure(f"вложение {name} не проходит проверку SHA256SUMS")
    for name in manifests:
        data = json.loads(asset_bytes(release["id"], assets[name]["id"]).decode())
        if data.get("commit") != info["commit"] or data.get("signed") is not False:
            raise Failure(f"{name}: коммит или signed не совпадают с тегом")
    return {"tag": tag, "commit": info["commit"], "assets": len(assets), "url": release.get("html_url")}


def safe_extract(archive: Path, target: Path) -> None:
    # Формат определяется по содержимому: APK — это ZIP, а имя архива может быть любым.
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as bundle:
            for member in bundle.namelist():
                if member.startswith("/") or ".." in Path(member).parts:
                    raise Failure(f"небезопасный путь в архиве: {member}")
            bundle.extractall(target)
    else:
        with tarfile.open(archive) as bundle:
            bundle.extractall(target, filter="data")


def fetch(tag: str, platform_name: str, out: Path) -> dict:
    """Скачать и проверить артефакт указанного релиза — материал для возврата потребителя."""
    release = find_release(tag)
    if not release:
        raise Failure(f"нет релиза {tag}")
    name = artifact_name(platform_name, platform_entry(platform_name)["architectures"][0], tag)
    assets = {item["name"]: item for item in release.get("assets", [])}
    if name not in assets or "SHA256SUMS" not in assets:
        raise Failure(f"в релизе {tag} нет {name} или SHA256SUMS")
    sums = {}
    for line in asset_bytes(release["id"], assets["SHA256SUMS"]["id"]).decode().splitlines():
        digest, _, item = line.partition("  ")
        sums[item] = digest
    content = asset_bytes(release["id"], assets[name]["id"])
    if hashlib.sha256(content).hexdigest() != sums.get(name):
        raise Failure(f"{name}: контрольная сумма не совпадает с SHA256SUMS релиза")
    out.mkdir(parents=True, exist_ok=True)
    archive = out / name
    archive.write_bytes(content)
    target = out / "current"
    if target.exists():
        shutil.rmtree(target)
    target.mkdir()
    safe_extract(archive, target)
    return {"tag": tag, "version": tag[1:], "archive": str(archive), "dir": str(target)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("plan", "check", "notes", "verify"):
        sub.add_parser(name).add_argument("--tag", required=True)
    publish_parser = sub.add_parser("publish")
    publish_parser.add_argument("--tag", required=True)
    publish_parser.add_argument("--dir", required=True, type=Path)
    fetch_parser = sub.add_parser("fetch")
    fetch_parser.add_argument("--tag", required=True)
    fetch_parser.add_argument("--platform", required=True)
    fetch_parser.add_argument("--out", required=True, type=Path)
    rollback_parser = sub.add_parser("rollback")
    rollback_parser.add_argument("--to", required=True)
    rollback_parser.add_argument("--platform", required=True)
    rollback_parser.add_argument("--out", required=True, type=Path)
    rollback_parser.add_argument("--install", default="")
    rollback_parser.add_argument("--verify", dest="verify_command", default="")
    args = parser.parse_args()
    try:
        if args.command == "plan":
            data = plan(args.tag)
        elif args.command == "check":
            data = check(args.tag)
        elif args.command == "notes":
            data = {"notes": notes(args.tag)}
        elif args.command == "publish":
            data = publish(args.tag, args.dir)
        elif args.command == "verify":
            data = verify(args.tag)
        elif args.command == "fetch":
            data = fetch(args.tag, args.platform, args.out)
        else:
            data = fetch(args.to, args.platform, args.out)
            for command in (args.install, args.verify_command):
                if command:
                    run(command.format(dir=data["dir"], version=data["version"], tag=args.to), cwd=args.out)
        report(f"release-{args.command}", data)
        return 0
    except Failure as error:
        say(f"ПРОВАЛ: {error}")
        report(f"release-{args.command}", {"status": "failed", "error": str(error)[:500]})
        return 1


if __name__ == "__main__":
    sys.exit(main())
