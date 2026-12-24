#!/usr/bin/env python3
"""Заполнить идентификаторы виртуальной машины в config.plist перед сборкой образа.

ROM должен совпадать с MAC-адресом порта инстанса, на котором будет установлена macOS.
Серийный номер, MLB и UUID генерируются, если не заданы: они не являются учётными данными,
но не должны повторяться между стендами.

Использование:
    python3 set_platform_info.py --config <config.plist> --rom aa:bb:cc:dd:ee:ff [--serial S] [--mlb M] [--uuid U]
"""
import argparse
import plistlib
import re
import sys
import uuid

ap = argparse.ArgumentParser()
ap.add_argument('--config', required=True, help='путь к config.plist')
ap.add_argument('--rom', required=True, help='MAC-адрес порта инстанса')
ap.add_argument('--serial', default=None, help='серийный номер; по умолчанию генерируется')
ap.add_argument('--mlb', default=None, help='MLB; по умолчанию генерируется')
ap.add_argument('--uuid', default=None, help='SystemUUID; по умолчанию генерируется')
args = ap.parse_args()

if not re.fullmatch(r'(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}', args.rom):
    sys.exit('ROM должен быть MAC-адресом из шести байт')
serial = args.serial or 'SERIAL' + uuid.uuid4().hex[:5].upper()
mlb = args.mlb or 'MLB' + uuid.uuid4().hex[:14].upper()
system_uuid = args.uuid or str(uuid.uuid4())

with open(args.config, 'rb') as f:
    config = plistlib.load(f)
generic = config['PlatformInfo']['Generic']
generic['ROM'] = bytes.fromhex(args.rom.replace(':', ''))
generic['SystemSerialNumber'] = serial
generic['MLB'] = mlb
generic['SystemUUID'] = system_uuid
with open(args.config, 'wb') as f:
    plistlib.dump(config, f, sort_keys=False)
print(f'config updated: serial={serial} mlb={mlb} uuid={system_uuid} rom={args.rom}')
