#!/usr/bin/env python3
"""iOS: сборка приложения симулятора и smoke на macOS-стенде.
Сборка выполняется прямыми бинарниками Xcode (swiftc и SDK симулятора), симулятор запускается
прямым бинарником CoreSimulator: шимы xcrun и xcodebuild на стенде могут зависать на проверке
лицензии и сканировании защиты.
"""
from __future__ import annotations

import argparse
import json
import plistlib
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

# Каталог скрипта в путях импорта: встраиваемый Python на Windows не добавляет его сам.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import (ROOT, EnvironmentFailure, Failure, failure_report, artifact_name, env, exe, make_manifest, platform_entry, product, profile, report,
                    run, say, scan_secrets, target_dir, write_checksums, write_json)


def developer_dir() -> Path:
    value = env("XCODE_DEVELOPER_DIR")
    if not value:
        raise EnvironmentFailure("не задан XCODE_DEVELOPER_DIR")
    return Path(value)


def simctl() -> Path:
    roots = [developer_dir() / "Library" / "PrivateFrameworks",
             Path("/Library/Developer/PrivateFrameworks")]
    for root in roots:
        candidate = root / "CoreSimulator.framework" / "Versions" / "A" / "Resources" / "bin" / "simctl"
        if candidate.is_file():
            return candidate
    raise EnvironmentFailure("не найден бинарник CoreSimulator (simctl)")


def sim(*args, timeout: int = 600, capture: bool = True):
    return run([str(simctl()), *args], capture=capture, timeout=timeout)


def build() -> Path:
    settings = product().get("ios") or {}
    for key in ("bundle_id", "sources", "core", "lib"):
        if key not in settings:
            raise Failure(f"в ci/product.json не задано ios.{key}")
    arch = platform_entry("ios")["architectures"][0]
    target = f"{arch}-apple-ios"
    build_dir = target_dir("ios")
    run(f"cargo build --release -p {settings['core']} --lib --target {target}", env_extra={"CARGO_TARGET_DIR": str(build_dir)})
    run(f"cargo build --release -p {settings['core']} --lib", env_extra={"CARGO_TARGET_DIR": str(build_dir)})
    lib = build_dir / target / "release" / f"lib{settings['lib']}.a"
    if not lib.is_file():
        raise Failure(f"нет статической библиотеки {lib}")
    sdk = developer_dir() / "Platforms" / "iPhoneSimulator.platform" / "Developer" / "SDKs" / "iPhoneSimulator.sdk"
    swiftc = developer_dir() / "Toolchains" / "XcodeDefault.xctoolchain" / "usr" / "bin" / "swiftc"
    deployment = settings.get("deployment_target", "15.0")
    dist = ROOT / "dist" / "ios"
    if dist.exists():
        shutil.rmtree(dist)
    app = dist / "Zephyr.app"
    app.mkdir(parents=True)
    sources = [str(item) for item in sorted((ROOT / settings["sources"]).rglob("*.swift"))]
    run([str(swiftc), "-sdk", str(sdk), "-target", f"{target}{deployment}-simulator",
         "-import-objc-header", str(ROOT / settings["sources"] / "bridge.h"),
         "-L", str(lib.parent), f"-l{settings['lib']}", "-o", str(app / "Zephyr"), *sources], cwd=app)
    with (app / "Info.plist").open("wb") as handle:
        plistlib.dump({"CFBundleIdentifier": settings["bundle_id"], "CFBundleExecutable": "Zephyr",
                       "CFBundleName": "Zephyr", "CFBundlePackageType": "APPL", "CFBundleVersion": "1",
                       "CFBundleShortVersionString": "1.0", "MinimumOSVersion": deployment,
                       "UILaunchScreen": {}, "UIDeviceFamily": [1]}, handle)
    files = [item for item in app.rglob("*") if item.is_file()]
    name = artifact_name("ios", arch)
    write_json(app / "manifest.json", make_manifest(profile()["product"]["id"], "ios", arch, files, app, name))
    write_checksums(app, files + [app / "manifest.json"])
    scan_secrets([app])
    archive = ROOT / "dist" / name
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
        for item in sorted(app.rglob("*")):
            if item.is_file():
                bundle.write(item, item.relative_to(dist).as_posix())
    say(f"артефакт: {archive.relative_to(ROOT)}")
    return archive


def pick_device() -> str:
    booted = json.loads(sim("list", "devices", "booted", "-j").stdout or "{}")
    for devices in (booted.get("devices") or {}).values():
        for item in devices:
            if item.get("state") == "Booted":
                return item["udid"]
    available = json.loads(sim("list", "devices", "available", "-j").stdout or "{}")
    for runtime, devices in (available.get("devices") or {}).items():
        if "iOS" not in runtime:
            continue
        for item in devices:
            if item.get("isAvailable"):
                sim("boot", item["udid"])
                return item["udid"]
    raise EnvironmentFailure("нет доступного симулятора iOS")


def smoke(app: Path) -> dict:
    settings = product()["ios"]
    udid = pick_device()
    sim("install", udid, str(app))
    sim("launch", udid, settings["bundle_id"])
    time.sleep(5)
    shot = ROOT / "dist" / "ios" / "screen.png"
    shot.parent.mkdir(parents=True, exist_ok=True)
    sim("io", udid, "screenshot", str(shot))
    if not shot.is_file() or shot.stat().st_size < 1024:
        raise Failure("снимок экрана симулятора не получен")
    container = sim("get_app_container", udid, settings["bundle_id"], "data").stdout.strip()
    rendered = Path(container) / "Documents" / "ui.txt"
    if not rendered.is_file() or settings.get("expect", "") not in rendered.read_text(encoding="utf-8"):
        raise Failure("приложение не записало отрисованный текст интерфейса")
    return {"udid": udid, "ui": "ok", "screenshot": str(shot.relative_to(ROOT))}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--step", default="all", choices=["build", "smoke", "all"])
    args = parser.parse_args()
    job = "build-ios"
    try:
        data = {}
        app = ROOT / "dist" / "ios" / "Zephyr.app"
        if args.step in ("build", "all"):
            data["artifact"] = str(build().relative_to(ROOT))
        if args.step in ("smoke", "all"):
            data.update(smoke(app))
        report(job, data)
        return 0
    except Failure as error:
        failure_report(job, error)
        return 1


if __name__ == "__main__":
    sys.exit(main())
