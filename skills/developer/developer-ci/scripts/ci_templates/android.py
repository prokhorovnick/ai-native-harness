#!/usr/bin/env python3
"""Android: сборка APK под архитектуру устройства и контейнера, запуск в redroid, проверка интерфейса."""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

# Каталог скрипта в путях импорта: встраиваемый Python на Windows не добавляет его сам.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import (ROOT, EnvironmentFailure, Failure, failure_report, artifact_name, env, make_manifest, platform_entry, product, profile, report, run,
                    say, scan_secrets, target_dir, write_checksums, write_json)

ABI = {"aarch64": ("aarch64-linux-android", "arm64-v8a"), "x86_64": ("x86_64-linux-android", "x86_64")}


def sdk_home() -> Path:
    value = env("ANDROID_HOME")
    if not value:
        raise EnvironmentFailure("не задан ANDROID_HOME")
    return Path(value)


def ndk_home() -> Path:
    value = env("ANDROID_NDK_HOME")
    if not value:
        candidates = sorted((sdk_home() / "ndk").glob("*"))
        if not candidates:
            raise EnvironmentFailure("не найден NDK: задайте ANDROID_NDK_HOME")
        value = str(candidates[-1])
    return Path(value)


def latest(pattern: str) -> Path:
    items = sorted(sdk_home().glob(pattern))
    if not items:
        raise EnvironmentFailure(f"в Android SDK нет {pattern}")
    return items[-1]


def build_apk(arch: str, out: Path) -> Path:
    settings = product().get("android") or {}
    for key in ("package", "activity", "lib", "core", "path"):
        if key not in settings:
            raise Failure(f"в ci/product.json не задано android.{key}")
    triple, abi = ABI[arch]
    min_sdk = int(settings.get("min_sdk", 26))
    target_sdk = int(settings.get("target_sdk", 35))
    api = int(settings.get("ndk_api", min_sdk))
    build_dir = target_dir(f"android-{arch}")
    linker = ndk_home() / "toolchains" / "llvm" / "prebuilt" / "linux-x86_64" / "bin" / f"{triple}{api}-clang"
    run(f"cargo build --release -p {settings['core']} --lib --target {triple}",
        env_extra={"CARGO_TARGET_DIR": str(build_dir),
                   f"CARGO_TARGET_{triple.upper().replace('-', '_')}_LINKER": str(linker)})
    lib = build_dir / triple / "release" / f"lib{settings['lib']}.so"
    if not lib.is_file():
        raise Failure(f"нет библиотеки {lib}")
    jar = latest("platforms/android-*/android.jar")
    tools = latest("build-tools/*")
    work = ROOT / "build" / f"android-{arch}"
    if work.exists():
        shutil.rmtree(work)
    classes = work / "classes"
    classes.mkdir(parents=True)
    sources = sorted((ROOT / settings["path"]).rglob("*.java"))
    if not sources:
        raise Failure("нет исходников Java")
    run(["javac", "-source", "17", "-target", "17", "-classpath", str(jar), "-d", str(classes), *sources])
    dex = work / "dex"
    dex.mkdir()
    run([str(tools / "d8"), "--lib", str(jar), "--output", str(dex),
         *[str(item) for item in classes.rglob("*.class")]])
    if not (dex / "classes.dex").is_file():
        raise Failure("d8 не создал classes.dex")
    unsigned = work / "unsigned.apk"
    run([str(tools / "aapt2"), "link", "-o", str(unsigned), "-I", str(jar),
         "--manifest", str(ROOT / settings["path"] / "AndroidManifest.xml"),
         "--min-sdk-version", str(min_sdk), "--target-sdk-version", str(target_sdk)])
    with zipfile.ZipFile(unsigned, "a") as bundle:
        bundle.write(dex / "classes.dex", "classes.dex")
        bundle.write(lib, f"lib/{abi}/lib{settings['lib']}.so")
    aligned = work / "aligned.apk"
    run([str(tools / "zipalign"), "-p", "-f", "4", str(unsigned), str(aligned)])
    keystore = build_dir / "debug.keystore"
    if not keystore.is_file():
        run(["keytool", "-genkeypair", "-keystore", str(keystore), "-storepass", "android", "-keypass", "android",
             "-alias", "androiddebugkey", "-keyalg", "RSA", "-keysize", "2048", "-validity", "10000",
             "-dname", "CN=Android Debug,O=Android,C=US"])
    out.parent.mkdir(parents=True, exist_ok=True)
    run([str(tools / "apksigner"), "sign", "--ks", str(keystore), "-ks-pass", "pass:android", "-key-pass", "pass:android",
         "--ks-key-alias", "androiddebugkey", "--out", str(out), str(aligned)])
    return out


def adb(*args, serial: str | None = None, timeout: int = 180):
    command = [env("ADB", "adb")]
    if serial:
        command += ["-s", serial]
    return run([*command, *args], capture=True, timeout=timeout)


def smoke(apk: Path) -> dict:
    """Запуск на контейнере redroid с явным серийным номером и проверка интерфейса."""
    settings = product()["android"]
    adb("connect", env("ANDROID_SERIAL_HOST", "localhost:5555"))
    devices = adb("devices").stdout.splitlines()[1:]
    serials = [line.split()[0] for line in devices if len(line.split()) >= 2 and line.split()[1] == "device"]
    if not serials:
        raise EnvironmentFailure("нет подключённого устройства redroid: инфраструктурный сбой стенда")
    serial = serials[0]
    # На устройстве может стоять прежняя сборка с другим ключом подписи (отладочный ключ создаётся
    # заново для каждой области кэша): удаляем её, иначе установка поверх отклоняется.
    subprocess.run([env("ADB", "adb"), "-s", serial, "uninstall", settings["package"]],
                   capture_output=True, text=True, timeout=180)
    adb("install", "-r", str(apk), serial=serial, timeout=600)
    adb("shell", "am", "start", "-W", "-n", f"{settings['package']}/{settings['activity']}", serial=serial)
    time.sleep(3)
    adb("shell", "uiautomator", "dump", "/sdcard/zephyr-ui.xml", serial=serial)
    dump = adb("shell", "cat", "/sdcard/zephyr-ui.xml", serial=serial).stdout
    if settings.get("expect") and settings["expect"] not in dump:
        raise Failure("в интерфейсе нет ожидаемого текста")
    shot = ROOT / "dist" / "android" / "screen.png"
    shot.parent.mkdir(parents=True, exist_ok=True)
    with shot.open("wb") as handle:
        subprocess.run([env("ADB", "adb"), "-s", serial, "exec-out", "screencap", "-p"], stdout=handle, check=True, timeout=180)
    if shot.stat().st_size < 1024:
        raise Failure("снимок экрана меньше 1 КБ")
    return {"serial": serial, "ui": "ok", "screenshot": str(shot.relative_to(ROOT))}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--step", default="all", choices=["build", "smoke", "all"])
    args = parser.parse_args()
    job = "build-android"
    try:
        data = {}
        dist = ROOT / "dist" / "android"
        emulator = dist / "zephyr-android-x86_64.apk"
        if args.step in ("build", "all"):
            dist.mkdir(parents=True, exist_ok=True)
            device_arch = platform_entry("android")["architectures"][0]
            emulator_arch = product()["android"].get("emulator_arch", "x86_64")
            release = build_apk(device_arch, dist / artifact_name("android", device_arch))
            emulator = build_apk(emulator_arch, dist / f"zephyr-android-{emulator_arch}.apk")
            files = [release, emulator]
            write_json(dist / "manifest.json",
                       make_manifest(profile()["product"]["id"], "android", device_arch, files, dist, release.name))
            write_checksums(dist, files + [dist / "manifest.json"])
            scan_secrets([dist])
            data["artifact"] = str(release.relative_to(ROOT))
        if args.step in ("smoke", "all"):
            data.update(smoke(emulator))
        report(job, data)
        return 0
    except Failure as error:
        failure_report(job, error)
        return 1


if __name__ == "__main__":
    sys.exit(main())
