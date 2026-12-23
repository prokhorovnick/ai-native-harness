#!/usr/bin/env python3
"""Upload a file to Glance as a private image with properties (streaming, no extra deps).

CloudCore limitation: direct PUT /v2/images/{id}/file for images larger than ~1.5-2 GB fails with
nginx 504 after ~120 s (1 GB takes ~64 s); do not upload ISO/Windows images this way, and do not use
web-download import. Upload only the small WinPE qcow2 image (win11-iot-ltsc-2024-pe, ~35 s).

Usage:
  glance_upload.py <file> <image-name> <disk_format> [prop=value ...] [--replace]

Example:
  glance_upload.py win11-iot-ltsc-2024-pe.qcow2 win11-iot-ltsc-2024-pe qcow2 \
      os_type=windows hw_firmware_type=bios hw_vif_model=e1000e architecture=x86_64 --replace
"""
import http.client
import os
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import os_cloud as oc  # noqa: E402

args = [a for a in sys.argv[1:]]
replace = '--replace' in args
args = [a for a in args if a != '--replace']
if len(args) < 3:
    print(__doc__)
    sys.exit(2)
file_path, name, disk_format = args[0], args[1], args[2]
props = {}
for a in args[3:]:
    k, v = a.split('=', 1)
    props[k] = v

imgs = oc.call('GET', 'image', '/v2/images?limit=500')['images']
same = [i for i in imgs if i.get('name') == name]
if same:
    if not replace:
        print('image exists:', same[0]['id'], same[0]['status'], 'size', same[0].get('size'))
        sys.exit(0)
    for i in same:
        print('deleting old image', i['id'], i['status'])
        try:
            oc.call('DELETE', 'image', f"/v2/images/{i['id']}")
        except Exception as e:  # noqa: BLE001
            print('delete failed:', e)

body = {'name': name, 'disk_format': disk_format, 'container_format': 'bare', 'visibility': 'private'}
body.update({k: str(v) for k, v in props.items()})
img = oc.call('POST', 'image', '/v2/images', body)
img_id = img['id']
print('created image', img_id, 'status', img['status'])

size = os.path.getsize(file_path)
u = urllib.parse.urlparse(oc.endpoint('image') + f'/v2/images/{img_id}/file')
conn = http.client.HTTPSConnection(u.hostname, timeout=1800)
conn.putrequest('PUT', u.path + ('?' + u.query if u.query else ''))
conn.putheader('X-Auth-Token', oc.token())
conn.putheader('Content-Type', 'application/octet-stream')
conn.putheader('Content-Length', str(size))
conn.endheaders()
t0 = time.time()
sent = 0
with open(file_path, 'rb') as f:
    while True:
        chunk = f.read(4 * 1024 * 1024)
        if not chunk:
            break
        conn.send(chunk)
        sent += len(chunk)
        if sent % (128 * 1024 * 1024) < 4 * 1024 * 1024:
            el = max(time.time() - t0, 0.01)
            print(f'  sent {sent / 1048576:.0f}/{size / 1048576:.0f} MiB {sent / 1048576 / el:.1f} MiB/s', flush=True)
resp = conn.getresponse()
rb = resp.read()
print('upload http', resp.status, f'in {time.time() - t0:.0f}s')
if resp.status not in (200, 204):
    print(rb[:300])
    sys.exit(1)

for _ in range(120):
    im = oc.call('GET', 'image', f'/v2/images/{img_id}')
    if im['status'] == 'active':
        print('active:', im['id'], 'checksum', im.get('checksum'), 'size', im.get('size'))
        break
    if im['status'] == 'killed':
        print('image killed')
        sys.exit(1)
    time.sleep(3)
else:
    print('timeout waiting for active')
    sys.exit(1)
