#!/usr/bin/env python3
"""Собрать загрузочный образ macOS для установки без сети.

В среде восстановления нет сети, поэтому пакет установки и сценарий установки кладутся
в неразмеченную область образа (RAW_OFFSET, после раздела восстановления). В терминале
среды восстановления достаточно команд:

    mkdir -p /Library/Zephyr
    dd if=/dev/disk0 of=/Library/Zephyr/admin-skipsetup.pkg bs=1 skip=<RAW_OFFSET> count=<размер>
    dd if=/dev/disk0 of=/Library/Zephyr/zephyr-install.sh bs=1 skip=<RAW_OFFSET+SLOT> count=<размер>
    sh /Library/Zephyr/zephyr-install.sh 2>&1 | tee /Library/Logs/zephyr-install.log

Драйвер APFS (apfs.efi) должен лежать в boottree/EFI/OC/Drivers: без него загрузчик
не видит установочный том и установленную систему. Параметры загрузки — `keepsyms=1 -v`
(без `-s`: однопользовательский режим не нужен, установка идёт из терминала recovery).
"""
import hashlib
import os
import plistlib
import subprocess
import sys

B = os.environ.get('MACOS_BUILDER_ROOT', os.path.expanduser('~/.local/share/manage-macos/builder'))
OC = f'{B}/boottree/EFI/OC'
PKG = os.environ.get('MACOS_INSTALL_PKG', f'{B}/out/admin-skipsetup.pkg')
RAW_OFFSET = 4 * 1024 ** 3
SLOT = 16384
BOOT_ARGS = 'keepsyms=1 -v'
NVRAM_GUID = '7C436110-AB2A-4BBB-A880-FE41995C9F82'

INSTALL_SH = r'''#!/bin/sh
# Установка macOS с пакетом: запускается в терминале среды восстановления.
report() { echo "[$(date '+%H:%M:%S')] ZEPHYR $*"; }
report "install start"
diskutil list
diskutil addPartition disk0s2 APFS MACOS 0
report "addPartition rc=$?"
diskutil list
for d in /dev/disk0s*; do diskutil mount "$d" >/dev/null 2>&1; done
ls -l /Volumes
cp /Library/Zephyr/admin-skipsetup.pkg /Volumes/MACOS/admin-skipsetup.pkg
report "pkg copy rc=$? size=$(stat -f %z /Volumes/MACOS/admin-skipsetup.pkg 2>/dev/null)"
APP=$(ls -d /Install\ macOS*.app 2>/dev/null | head -1)
report "installer: $APP"
"$APP/Contents/Resources/startosinstall" --agreetolicense --volume /Volumes/MACOS --nointeraction --installpackage /Volumes/MACOS/admin-skipsetup.pkg
report "startosinstall rc=$?"
'''


def main() -> None:
    if not os.path.exists(f'{OC}/Drivers/apfs.efi'):
        raise SystemExit('нет apfs.efi в boottree/EFI/OC/Drivers — положите драйвер из раздела восстановления')
    cfg = plistlib.load(open(f'{OC}/config.plist', 'rb'))
    drivers = cfg['UEFI'].setdefault('Drivers', [])
    if not any(d.get('Path') == 'apfs.efi' for d in drivers):
        idx = next((i for i, d in enumerate(drivers) if d.get('Path') == 'OpenRuntime.efi'), len(drivers) - 1)
        drivers.insert(idx + 1, {'Path': 'apfs.efi', 'Enabled': True})
    cfg['NVRAM']['Add'][NVRAM_GUID]['boot-args'] = BOOT_ARGS
    with open(f'{OC}/config.plist', 'wb') as handle:
        plistlib.dump(cfg, handle, sort_keys=False)
    print('UEFI Drivers:', [d.get('Path') for d in drivers], '| boot-args:', BOOT_ARGS)

    here = os.path.dirname(os.path.abspath(__file__))
    subprocess.run([sys.executable, os.path.join(here, 'update_efi.py')], check=True,
                   env=dict(os.environ, MACOS_BUILDER_SKIP_CONVERT='1'))

    pkg = open(PKG, 'rb').read()
    script = INSTALL_SH.encode()
    for blob in (pkg, script):
        if len(blob) > SLOT:
            raise SystemExit(f'файл длиной {len(blob)} не помещается в слот {SLOT}')
    with open(f'{B}/combined.raw', 'r+b') as handle:
        handle.seek(RAW_OFFSET)
        handle.write(b'\0' * (SLOT * 2))
        handle.seek(RAW_OFFSET)
        handle.write(pkg)
        handle.seek(RAW_OFFSET + SLOT)
        handle.write(script)
    print('pkg: skip', RAW_OFFSET, 'count', len(pkg), 'md5', hashlib.md5(pkg).hexdigest())
    print('script: skip', RAW_OFFSET + SLOT, 'count', len(script))

    qcow = f'{B}/macos-opencore-boot.qcow2'
    subprocess.run(['qemu-img', 'convert', '-c', '-O', 'qcow2', f'{B}/combined.raw', qcow], check=True)
    digest = hashlib.sha256(open(qcow, 'rb').read()).hexdigest()
    print('qcow2', os.path.getsize(qcow), digest)


if __name__ == '__main__':
    main()
