#!/usr/bin/env python3
"""Собирает загрузочный PE-образ Windows-стенда (qcow2) из файлов установочного ISO.

Схема загрузки: MBR Windows 7 и загрузочный сектор раздела FAT32 (код Windows PE,
ищет `bootmgr`) → `bootmgr` → BCD установочного ISO → `boot.sdi` + `boot.wim`
(Microsoft Windows PE) → `stand-setup.cmd`: буквы разделов, загрузка `install.wim`
и ответа по HTTP, применение образа, копирование OEM, `bcdboot` в чистое
хранилище BCD, выключение.

Секреты в образ не попадают: ответ (`autounattend.xml`, `oem/*`) скачивается во
время установки с временного HTTP-сервера и после установки удаляется.

Запуск на Linux без Windows:
    python3 build_pe_image.py --iso-files DIR --curl FILE --tools-ip IP --port 8080 \
        --out pe.qcow2 [--size-gb 40] [--work DIR]

`--iso-files` — каталог с файлами ISO: `bootmgr`, `boot/bcd`, `boot/boot.sdi`,
`sources/boot.wim`. Нужны `sfdisk`, `mkfs.vfat`, `mtools` (`mmd`, `mcopy`),
`wimlib-imagex`, `qemu-img` и `ms-sys` (сборка из исходников: github.com/pbatard/ms-sys).
Загрузочный код GRUB не подходит: его модуль `ntldr` не передаёт `bootmgr` регистры
SI/DI, и `bootmgr` зависает на первом же обращении к диску.
"""
import argparse
import os
import struct
import subprocess
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument('--iso-files', required=True)
ap.add_argument('--curl', required=True, help='файл curl.exe из install.wim')
ap.add_argument('--tools-ip', required=True, help='адрес временного HTTP-сервера с install.wim')
ap.add_argument('--port', type=int, default=8080)
ap.add_argument('--out', required=True)
ap.add_argument('--size-gb', type=int, default=40)
ap.add_argument('--work', default=None)
ap.add_argument('--ms-sys', default='ms-sys', help='путь к ms-sys')
args = ap.parse_args()

# В Debian служебные программы лежат в /usr/sbin, которого нет в PATH обычного пользователя.
os.environ["PATH"] = f"{os.environ.get('PATH', '')}:/usr/local/sbin:/usr/sbin:/sbin"

SECTOR = 512
P1_START = 2048            # первый раздел начинается после 1 МиБ: там лежит core.img
P1_SECTORS = 2097152       # 1 ГиБ, FAT32, активный
P2_START = P1_START + P1_SECTORS

SETUP = r"""@echo off
setlocal EnableExtensions
echo [stand] start %DATE% %TIME%
set TOOLS=__TOOLS_IP__
set BASE=http://%TOOLS%:__PORT__

rem 1. Дождаться сети: проверка по TCP, ICMP до сервера может быть запрещён
:netwait
curl.exe -s -f -o nul --connect-timeout 5 %BASE%/answer/autounattend.xml
if not errorlevel 1 goto netok
echo [stand] waiting for network
ping -n 4 127.0.0.1 >nul
goto netwait
:netok
echo [stand] network ok

rem 2. Буквы разделов: 1 — загрузочный (FAT32), 2 — Windows (NTFS)
(
echo select disk 0
echo select partition 1
echo assign letter=S
echo select partition 2
echo format fs=ntfs quick label=Windows
echo assign letter=W
echo exit
) > X:\diskpart.txt
diskpart /s X:\diskpart.txt
if not exist S:\ goto fail
if not exist W:\ goto fail
echo [stand] partitions ready > S:\stand.log

rem 3. Установочный образ
:download
echo [stand] download install.wim
curl.exe -f -S --retry 5 --retry-delay 5 --connect-timeout 20 -o W:\install.wim %BASE%/install.wim >> S:\stand.log 2>&1
if errorlevel 1 goto retry
if not exist W:\install.wim goto retry
goto apply
:retry
echo [stand] download retry >> S:\stand.log
ping -n 6 127.0.0.1 >nul
goto download

rem 4. Применение образа
:apply
echo [stand] apply image
dism /Apply-Image /ImageFile:W:\install.wim /Index:1 /ApplyDir=W:\ >> S:\stand.log 2>&1
if errorlevel 1 goto fail
del W:\install.wim

rem 5. Ответ и OEM
echo [stand] payload
curl.exe -f -S --retry 5 -o W:\unattend.xml %BASE%/answer/autounattend.xml >> S:\stand.log 2>&1
if errorlevel 1 goto fail
mkdir W:\OEM
for %%F in (provision.ps1 idle-shutdown.ps1 provision.json) do (
  curl.exe -f -S --retry 5 -o W:\OEM\%%F %BASE%/answer/oem/%%F >> S:\stand.log 2>&1
  if errorlevel 1 goto fail
)
mkdir W:\Windows\Panther
copy /y W:\unattend.xml W:\Windows\Panther\unattend.xml >nul
del W:\unattend.xml
curl.exe -f -S --retry 5 -o W:\Windows\System32\Sysprep\ActionFiles\Specialize.xml %BASE%/answer/Specialize.xml >> S:\stand.log 2>&1
if errorlevel 1 goto fail

rem 6. Загрузчик: чистое хранилище BCD вместо установочного
echo [stand] bootloader
del /f /q S:\boot\bcd
bcdboot W:\Windows /s S: /f BIOS >> S:\stand.log 2>&1
if errorlevel 1 goto fail
echo installed %DATE% %TIME% >> S:\stand.log
echo [stand] done
wpeutil shutdown
exit /b 0

:fail
echo [stand] FAILED
if exist S:\ echo failed %DATE% %TIME% >> S:\stand.log
exit /b 1
"""

STARTNET = "wpeinit\r\nX:\\stand-setup.cmd\r\n"


def run(cmd: list[str], **kwargs) -> None:
    subprocess.run([str(part) for part in cmd], check=True, **kwargs)


def main() -> None:
    iso = Path(args.iso_files).resolve()
    curl = Path(args.curl).resolve()
    out = Path(args.out).resolve()
    work = Path(args.work).resolve() if args.work else out.parent / 'pe-build'
    work.mkdir(parents=True, exist_ok=True)
    raw = work / 'pe.raw'
    total = args.size_gb * 1024 ** 3
    p2_sectors = total // SECTOR - P2_START
    with open(raw, 'wb') as handle:
        handle.truncate(total)

    # 1. Таблица разделов MBR: активный FAT32 и раздел под Windows.
    table = (f"label: dos\nlabel-id: 0x5a455048\nunit: sectors\n"
             f"start={P1_START}, size={P1_SECTORS}, type=c, bootable\n"
             f"start={P2_START}, size={p2_sectors}, type=7\n")
    subprocess.run(['sfdisk', '--no-reread', str(raw)], input=table.encode(), check=True)
    run(['mkfs.vfat', '-F', '32', '-n', 'PEBOOT', '--offset', P1_START, raw, P1_SECTORS // 2])

    # 2. Загрузочная среда: один образ WinPE с меткой загрузки, curl и сценарий установки.
    pe_wim = work / 'pe-boot.wim'
    pe_wim.unlink(missing_ok=True)  # wimlib-imagex не перезаписывает существующий WIM
    run(['wimlib-imagex', 'export', iso / 'sources' / 'boot.wim', '1', pe_wim, '--boot'])
    setup = work / 'stand-setup.cmd'
    setup.write_text(SETUP.replace('__TOOLS_IP__', args.tools_ip).replace('__PORT__', str(args.port)), newline='\r\n')
    startnet = work / 'startnet.cmd'
    startnet.write_text(STARTNET, newline='')
    # wimlib-imagex принимает один --command; несколько команд подаются на стандартный ввод.
    commands = "\n".join([
        f'add "{curl}" "/Windows/System32/curl.exe"',
        f'add "{setup}" "/stand-setup.cmd"',
        f'add "{startnet}" "/Windows/System32/startnet.cmd"',
    ]) + "\n"
    subprocess.run(['wimlib-imagex', 'update', str(pe_wim)], input=commands.encode(), check=True)

    # 3. Содержимое загрузочного раздела — те же пути, что на установочном ISO.
    spec = f"{raw}@@{P1_START * SECTOR}"
    env = dict(os.environ, MTOOLS_SKIP_CHECK='1')

    def mtools(tool: str, *paths) -> None:
        run([tool, '-i', spec, *paths], env=env)

    mtools('mmd', '::/boot', '::/sources', '::/stand')
    mtools('mcopy', iso / 'bootmgr', '::/')
    mtools('mcopy', iso / 'boot' / 'bcd', '::/boot/bcd')
    mtools('mcopy', iso / 'boot' / 'boot.sdi', '::/boot/boot.sdi')
    mtools('mcopy', pe_wim, '::/sources/boot.wim')
    mtools('mcopy', setup, '::/stand/setup.cmd')

    # 4. Загрузочный код Windows: загрузочный сектор раздела FAT32 (PE, ищет bootmgr)
    #    и MBR Windows 7. Скрытые секторы в BPB — начало раздела: по ним код считает
    #    абсолютные адреса секторов.
    part1 = work / 'part1.img'
    run(['dd', f'if={raw}', f'of={part1}', 'bs=512', f'skip={P1_START}', f'count={P1_SECTORS}'])
    run([args.ms_sys, '--fat32pe', '--force', part1])
    with open(part1, 'r+b') as handle:
        handle.seek(0x1c)
        handle.write(struct.pack('<I', P1_START))
    run(['dd', f'if={part1}', f'of={raw}', 'bs=512', f'seek={P1_START}', 'conv=notrunc'])
    run([args.ms_sys, '--mbr7', '--force', raw])

    # 5. Тонкий qcow2.
    run(['qemu-img', 'convert', '-f', 'raw', '-O', 'qcow2', raw, out])
    print(f'pe image: {out} ({out.stat().st_size} байт, виртуальный размер {args.size_gb} ГиБ)')


if __name__ == '__main__':
    main()
