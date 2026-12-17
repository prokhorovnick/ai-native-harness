#!/usr/bin/env python3
"""Print the Windows editions (index, name, description) from install.wim inside a Windows ISO.
Usage: wim_images.py <windows.iso>
Streams the image (no mounting, no big memory): scans for the WIM XML metadata in UTF-16LE.
"""
import re
import sys

path = sys.argv[1]
pat_start = '<WIM>'.encode('utf-16-le')
pat_end = '</WIM>'.encode('utf-16-le')
found = []
with open(path, 'rb') as f:
    prev = b''
    while True:
        chunk = f.read(32 * 1024 * 1024)
        if not chunk:
            break
        buf = prev + chunk
        pos = 0
        while True:
            i = buf.find(pat_start, pos)
            if i < 0:
                break
            rest = buf[i:]
            while pat_end not in rest:
                more = f.read(4 * 1024 * 1024)
                if not more:
                    break
                rest += more
            j = rest.find(pat_end)
            if j < 0:
                break
            block = rest[:j + len(pat_end)].decode('utf-16-le', errors='replace')
            imgs = re.findall(r'<IMAGE[^>]*INDEX="(\d+)"[^>]*>(.*?)</IMAGE>', block, re.S)
            for idx, body in imgs:
                m = re.search(r'<NAME>(.*?)</NAME>', body)
                d = re.search(r'<DESCRIPTION>(.*?)</DESCRIPTION>', body)
                nm = m.group(1) if m else ''
                if nm.startswith('Windows ') or 'LTSC' in nm or 'Enterprise' in nm:
                    found.append((idx, nm, d.group(1) if d else ''))
            pos = i + len(pat_start)
        prev = buf[-len(pat_start):]
seen = set()
for idx, name, desc in found:
    key = (idx, name)
    if key in seen:
        continue
    seen.add(key)
    print(f'{idx}: {name} | {desc}')
if not found:
    print('no Windows images found in WIM metadata')
