#!/bin/sh
# Снимок существующих ресурсов namespace zephyr (без orders-*) и доступность app.
sudo k3s kubectl -n zephyr get deploy,sts,svc,cm,secret,pvc,pods -o json 2>/dev/null | python3 -c "
import json, sys
data = json.load(sys.stdin)
out = []
for item in data.get('items', []):
    meta = item.get('metadata', {})
    name = meta.get('name', '')
    if name.startswith('orders-') or name.startswith('orders'):
        continue
    out.append({'kind': item.get('kind'), 'name': name, 'uid': meta.get('uid'), 'created': meta.get('creationTimestamp'),
                'rv': meta.get('resourceVersion'),
                'image': (item.get('spec', {}).get('template', {}).get('spec', {}).get('containers') or [{}])[0].get('image'),
                'data_keys': sorted((item.get('data') or {}).keys())})
for row in sorted(out, key=lambda r: (r['kind'], r['name'])):
    print(json.dumps(row, ensure_ascii=False))
" | sha256sum | cut -c1-16
echo "app_http=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 http://127.0.0.1:30080/ 2>/dev/null)"
sudo k3s kubectl -n zephyr get pods 2>/dev/null | grep -v orders | tail -n +2 | awk '{print $1, $2, $3, $5}' | tr '\n' ';'
echo
