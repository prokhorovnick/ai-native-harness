#!/usr/bin/env python3
"""Патч OpenCore 1.0.8 RELEASE для i440fx: PIIX4 PM ищется на устройстве 1 вместо 7.

На i440fx OpenCore не находил ACPI PM timer (Timer address 0 from Failure),
в итоге CPUFrequency=0 и падение в CpuidPatches (#DE). Патч меняет четыре
константы адреса PIIX4 PMC в OpenCore.efi:
  0x3b000/0x3b002/0x3b080/0x3b040 -> 0xb000/0xb002/0xb080/0xb040.

Использование:
  python3 patch_opencore_i440.py <OpenCore.efi> <OpenCore-patched.efi>
"""
import hashlib
import pathlib
import sys

PATCHES = [
    (bytes.fromhex('b900b00300'), bytes.fromhex('b900b00000')),
    (bytes.fromhex('b902b00300'), bytes.fromhex('b902b00000')),
    (bytes.fromhex('b980b00300'), bytes.fromhex('b980b00000')),
    (bytes.fromhex('b940b00300'), bytes.fromhex('b940b00000')),
]


def main():
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    src = pathlib.Path(sys.argv[1])
    dst = pathlib.Path(sys.argv[2])
    data = bytearray(src.read_bytes())
    for old, new in PATCHES:
        count = data.count(old)
        if count != 1:
            raise SystemExit(f'pattern {old.hex()} found {count} times (expected 1) in {src}')
        idx = data.index(old)
        data[idx:idx + len(old)] = new
        print(f'patched at 0x{idx:x}: {old.hex()} -> {new.hex()}')
    dst.write_bytes(data)
    print('sha256', hashlib.sha256(data).hexdigest())


if __name__ == '__main__':
    main()
