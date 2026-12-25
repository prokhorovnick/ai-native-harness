#!/usr/bin/env python3
"""Настольная платформа (linux, windows, macos): сборка, упаковка, smoke."""
from __future__ import annotations

import argparse
import json
import shutil
import socket
import subprocess
import sys
import tarfile
import time
import urllib.request
import zipfile
from pathlib import Path

# Каталог скрипта в путях импорта: встраиваемый Python на Windows не добавляет его сам.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import (ROOT, EnvironmentFailure, Failure, failure_report, artifact_name, exe, make_manifest, platform_entry, product, profile, report, run,
                    say, scan_secrets, target_dir, write_checksums, write_json)


def build(platform_name: str) -> Path:
    target = target_dir(platform_name)
    run(profile()["development"]["commands"]["build"], env_extra={"CARGO_TARGET_DIR": str(target)})
    return target / "release"


def package(platform_name: str, release_dir: Path) -> Path:
    app = profile()["product"]["id"]
    arch = platform_entry(platform_name)["architectures"][0]
    binaries = product().get("binaries") or []
    if not binaries:
        raise Failure("в ci/product.json не заданы binaries")
    dist = ROOT / "dist" / platform_name
    if dist.exists():
        shutil.rmtree(dist)
    (dist / "bin").mkdir(parents=True)
    files = []
    for name in binaries:
        source = release_dir / exe(name)
        if not source.is_file():
            raise Failure(f"нет бинарника {source}: проверьте CARGO_TARGET_DIR и состав сборки")
        target = dist / "bin" / exe(name)
        shutil.copy2(source, target)
        files.append(target)
    archive_name = artifact_name(platform_name, arch)
    write_json(dist / "manifest.json", make_manifest(app, platform_name, arch, files, dist, archive_name))
    write_checksums(dist, files + [dist / "manifest.json"])
    scan_secrets([dist])
    archive = ROOT / "dist" / archive_name
    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
            for item in sorted(dist.rglob("*")):
                if item.is_file():
                    bundle.write(item, item.relative_to(dist).as_posix())
    else:
        with tarfile.open(archive, "w:gz") as bundle:
            for item in sorted(dist.rglob("*")):
                if item.is_file():
                    bundle.add(item, arcname=item.relative_to(dist).as_posix())
    say(f"артефакт: {archive.relative_to(ROOT)}")
    return archive


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_health(url: str, timeout: int = 30) -> dict:
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=5) as response:
                return json.loads(response.read().decode())
        except Exception as error:  # noqa: BLE001 — сервис ещё запускается
            last = error
            time.sleep(0.5)
    raise Failure(f"сервис не ответил на {url}: {last}")


def find_browser() -> str | None:
    if sys.platform == "win32":
        try:
            import winreg  # noqa: PLC0415 — только на Windows
            for subkey in (r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe",
                           r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe"):
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, subkey) as key:
                    return str(winreg.QueryValue(key, None))
        except OSError:
            return None
        return None
    for name in ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable", "microsoft-edge",
                 "chrome-headless-shell"):
        found = shutil.which(name)
        if found:
            return found
    return None


def ui_check(url: str, expect: str, shot: Path) -> dict:
    """Отрисовка интерфейса в браузере без окна: текст в DOM после выполнения сценариев и снимок."""
    browser = find_browser()
    if not browser:
        raise EnvironmentFailure("не найден браузер для проверки интерфейса")
    flags = ["--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars", "--virtual-time-budget=8000"]
    dom = run([browser, *flags, "--dump-dom", url], capture=True, timeout=180).stdout
    if expect not in dom:
        raise Failure(f"в отрисованной странице нет ожидаемого текста «{expect}»")
    run([browser, *flags, "--window-size=1024,768", f"--screenshot={shot}", url], capture=True, timeout=180)
    if not shot.is_file() or shot.stat().st_size < 1024:
        raise Failure("снимок интерфейса не получен")
    return {"ui": "ok", "screenshot": str(shot.relative_to(ROOT))}


def smoke(platform_name: str) -> dict:
    settings = product().get("smoke", {})
    dist = ROOT / "dist" / platform_name
    server = dist / "bin" / exe(settings.get("server", "zephyr-server"))
    client = dist / "bin" / exe(settings.get("client", "zephyr-cli"))
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    server_args = [item.format(port=port) for item in settings.get("server_args", ["--port", "{port}"])]
    log = (dist / "server.log").open("w", encoding="utf-8")
    process = subprocess.Popen([str(server), *server_args], cwd=dist, stdout=log, stderr=subprocess.STDOUT)
    try:
        health = wait_health(base + settings.get("health_path", "/health"))
        city = settings.get("city", "Москва")
        client_args = [item.format(url=base, city=city) for item in
                       settings.get("client_args", ["--url", "{url}", "--city", "{city}"])]
        result = run([str(client), *client_args], capture=True, timeout=60)
        if settings.get("expect", city) not in result.stdout:
            raise Failure("клиент не вывел ожидаемый текст")
        data = {"health": health.get("status"), "client_exit": result.returncode}
        if settings.get("ui_path"):
            data.update(ui_check(base + settings["ui_path"], settings.get("ui_expect", city), dist / "ui.png"))
        return data
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
        log.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--platform", required=True, choices=["linux", "windows", "macos"])
    parser.add_argument("--step", default="all", choices=["build", "package", "smoke", "all"])
    args = parser.parse_args()
    job = f"build-{args.platform}"
    try:
        data = {}
        release_dir = target_dir(args.platform) / "release"
        if args.step in ("build", "all"):
            release_dir = build(args.platform)
        if args.step in ("package", "all"):
            data["artifact"] = str(package(args.platform, release_dir).relative_to(ROOT))
        if args.step in ("smoke", "all"):
            data.update(smoke(args.platform))
        report(job, data)
        return 0
    except Failure as error:
        failure_report(job, error)
        return 1


if __name__ == "__main__":
    sys.exit(main())
