#!/usr/bin/env python3
import os, subprocess, hashlib, json, shutil
ROOT = os.environ.get('MACOS_BUILDER_ROOT', os.path.expanduser('~/.local/share/manage-macos/builder'))
B=ROOT
src=f'{B}/recovery-latest/com.apple.recovery.boot/BaseSystem.img'
raw=f'{B}/combined.raw'
START=1050624
SRC_START=409640
COUNT=5619224
subprocess.run(['sgdisk','-d','2','-n',f'2:{START}:{START+COUNT-1}','-t','2:af00','-c','2:MacOS Base System',raw], check=True)
with open(raw,'r+b') as out, open(src,'rb') as inp:
    out.seek(START*512); inp.seek(SRC_START*512)
    rem=COUNT*512
    while rem>0:
        b=inp.read(min(16*1024*1024, rem))
        if not b: raise RuntimeError('short read')
        out.write(b); rem-=len(b)
print('recovery 15.6.1 written into combined.raw')
