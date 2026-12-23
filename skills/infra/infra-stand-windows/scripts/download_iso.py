#!/usr/bin/env python3
"""Download a big image (Windows ISO) in parallel Range chunks with retries and SHA-256 check.

Usage:
  download_iso.py <url>[,<url2>...] <out_file> <size_bytes> <sha256> [--chunk-mb 16] [--threads 8]

Suitable for mirrors that drop long connections or rate-limit (archive.org 429): every chunk is an
independent Range request; sources are alternated on retries. Resumes if out_file already has whole chunks.
"""
import concurrent.futures
import hashlib
import os
import sys
import threading
import time
import urllib.request

urls_arg, out, size_s, sha_expected = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4].lower()
chunk_mb, threads = 16, 8
rest = sys.argv[5:]
for i, a in enumerate(rest):
    if a == '--chunk-mb':
        chunk_mb = int(rest[i + 1])
    if a == '--threads':
        threads = int(rest[i + 1])
SIZE = int(size_s)
CHUNK = chunk_mb * 1024 * 1024
SOURCES = [u.strip() for u in urls_arg.split(',') if u.strip()]
UA = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36'

if os.path.exists(out):
    start = os.path.getsize(out)
    if start > SIZE:
        os.remove(out)
        start = 0
    start -= start % CHUNK
    os.truncate(out, start)
else:
    start = 0
    open(out, 'wb').close()
print(f'start {start} / {SIZE}, chunk {chunk_mb} MiB, threads {threads}', flush=True)

lock = threading.Lock()
done = [start]
t0 = time.time()


def fetch(off):
    end = min(off + CHUNK, SIZE) - 1
    want = end - off + 1
    for attempt in range(12):
        src = SOURCES[(off // CHUNK + attempt) % len(SOURCES)]
        try:
            req = urllib.request.Request(src, headers={'User-Agent': UA, 'Range': f'bytes={off}-{end}'})
            with urllib.request.urlopen(req, timeout=60) as r:
                # Зеркало может проигнорировать Range и отдать весь файл (5 ГБ): читаем
                # не больше чанка, иначе процесс упирается в память и его убивает OOM.
                if getattr(r, 'status', 206) != 206:
                    print(f'retry {off}: status {getattr(r, "status", "?")} instead of 206', flush=True)
                    time.sleep(1 + attempt)
                    continue
                data = bytearray()
                while len(data) < want:
                    block = r.read(min(1 << 20, want - len(data)))
                    if not block:
                        break
                    data += block
            if len(data) == want:
                fd = os.open(out, os.O_RDWR)
                os.pwrite(fd, bytes(data), off)
                os.close(fd)
                with lock:
                    done[0] += want
                    el = max(time.time() - t0, 0.01)
                    print(f'{done[0]}/{SIZE} {(done[0] - start) / 1048576 / el:.1f} MiB/s', flush=True)
                return
            print(f'retry {off}: short read {len(data)} != {want}', flush=True)
        except Exception as e:  # noqa: BLE001
            print(f'retry {off}: {type(e).__name__} {str(e)[:80]}', flush=True)
        time.sleep(1 + attempt)
    raise RuntimeError(f'chunk failed at {off}')


offs = list(range(start, SIZE, CHUNK))
with concurrent.futures.ThreadPoolExecutor(threads) as ex:
    futs = [ex.submit(fetch, o) for o in offs]
    for f in concurrent.futures.as_completed(futs):
        f.result()

print('downloaded', os.path.getsize(out), flush=True)
h = hashlib.sha256()
with open(out, 'rb') as f:
    while True:
        b = f.read(8 * 1024 * 1024)
        if not b:
            break
        h.update(b)
got = h.hexdigest()
print('sha256', got, flush=True)
if got != sha_expected:
    print('SHA256 MISMATCH, expected', sha_expected)
    sys.exit(1)
print('sha256 ok')
