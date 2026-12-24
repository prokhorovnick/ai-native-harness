#!/usr/bin/env python3
"""Create the Linux desktop test VM in CloudCore (Neutron port + Nova server).

Usage:
  create_server.py --name <имя стенда> --network <сеть> --flavor <флейвор> \
      --image <образ> --sg <группа> --keypair <ключевая пара> \
      --config-out ~/.config/manage-linux/config.json
"""
import argparse
import base64
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import os_cloud as oc  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument('--name', required=True)
ap.add_argument('--network', required=True)
ap.add_argument('--flavor', required=True)
ap.add_argument('--image', required=True)
ap.add_argument('--sg', required=True)
ap.add_argument('--keypair', required=True)
ap.add_argument('--idle-minutes', type=int, default=30)
ap.add_argument('--config-dir', default=os.path.expanduser('~/.config/manage-linux'))
ap.add_argument('--config-out', default=None)
ap.add_argument('--pubkey-file', default=os.path.expanduser('~/.config/manage-linux/id_ed25519.pub'))
ap.add_argument('--no-config', action='store_true')
args = ap.parse_args()

servers = oc.call('GET', 'compute', '/servers/detail')['servers']
existing = [s for s in servers if s['name'] == args.name]
if existing:
    s = existing[0]
    print('server exists:', s['id'], s['status'], s['addresses'])
    if args.no_config:
        sys.exit(0)
    srv = s
else:
    flavor = next(f for f in oc.call('GET', 'compute', '/flavors/detail')['flavors'] if f['name'] == args.flavor)
    imgs = oc.call('GET', 'image', '/v2/images?limit=500')['images']
    img = next(i for i in imgs if i.get('name') == args.image and i['status'] == 'active')
    ports = oc.call('GET', 'network', '/v2.0/ports')['ports']
    port = next(p for p in ports if p.get('name') == args.name)
    ip = next(fi['ip_address'] for fi in port['fixed_ips'] if ':' not in fi['ip_address'])
    pub = open(os.path.expanduser(args.pubkey_file)).read().strip()
    mtu_unit = (
        "[Unit]\n"
        "Description=manage-linux: MTU 1400 and IPv4-only on eth0\n"
        "After=network-online.target\n"
        "Wants=network-online.target\n"
        "[Service]\n"
        "Type=oneshot\n"
        "RemainAfterExit=yes\n"
        "ExecStart=/bin/sh -c 'for i in /sys/class/net/*; do n=$(basename $i); [ $n = lo ] && continue; ip link set dev $n mtu 1400; echo 1 > /proc/sys/net/ipv6/conf/$n/disable_ipv6 2>/dev/null || true; done'\n"
        "[Install]\n"
        "WantedBy=multi-user.target\n"
    )
    user_data = (
        "#cloud-config\n"
        "users:\n"
        "  - name: tester\n"
        "    shell: /bin/bash\n"
        "    lock_passwd: true\n"
        "    sudo: ALL=(ALL) NOPASSWD:ALL\n"
        "    ssh_authorized_keys:\n"
        f"      - {pub}\n"
        "ssh_pwauth: false\n"
        "write_files:\n"
        "  - path: /etc/systemd/system/manage-mtu.service\n"
        "    permissions: '0644'\n"
        "    content: |\n"
        + ''.join('      ' + l + '\n' for l in mtu_unit.splitlines()) +
        "  - path: /etc/sysctl.d/99-manage-linux-ipv4-only.conf\n"
        "    permissions: '0644'\n"
        "    content: |\n"
        "      net.ipv6.conf.all.disable_ipv6 = 1\n"
        "      net.ipv6.conf.default.disable_ipv6 = 1\n"
        "runcmd:\n"
        "  - systemctl daemon-reload\n"
        "  - systemctl enable --now manage-mtu.service\n"
        "  - sysctl -p /etc/sysctl.d/99-manage-linux-ipv4-only.conf\n"
    )
    req = {
        'server': {
            'name': args.name,
            'flavorRef': flavor['id'],
            'imageRef': img['id'],
            'key_name': args.keypair,
            'networks': [{'port': port['id']}],
            'metadata': {'managed_by': 'manage-linux', 'kind': 'standard'},
            'user_data': base64.b64encode(user_data.encode()).decode(),
        }
    }
    srv = oc.call('POST', 'compute', '/servers', req)['server']
    print('server created', srv['id'])
    for _ in range(120):
        time.sleep(3)
        s = oc.call('GET', 'compute', '/servers/' + srv['id'])['server']
        print('status', s['status'])
        if s['status'] in ('ACTIVE', 'ERROR'):
            srv = s
            break

if args.no_config:
    sys.exit(0)

ips = [a['addr'] for n in srv['addresses'].values() for a in n if ':' not in a['addr']]
ip = ips[0] if ips else ip
cfg_dir = os.path.expanduser(args.config_dir)
os.makedirs(cfg_dir, exist_ok=True)
os.chmod(cfg_dir, 0o700)
cfg_path = os.path.expanduser(args.config_out) if args.config_out else os.path.join(cfg_dir, 'config.json')
cfg = {
    'name': args.name,
    'server_id': srv['id'],
    'ip': ip,
    'os_region': oc.secrets().get('os_region', 'ru-central'),
    'idle_minutes': args.idle_minutes,
    'start_timeout_seconds': 300,
    'tool_timeout_ms': 180000,
    'call_deadline_ms': 540000,
    'ssh': {
        'host': ip,
        'port': 22,
        'user': 'tester',
        'key': os.path.join(cfg_dir, 'id_ed25519'),
        'known_hosts': os.path.join(cfg_dir, 'known_hosts'),
    },
    'display': ':99',
    'paths': {
        'work_dir': '/home/tester/work',
        'keepalive': '/run/manage-linux/keepalive',
        'active_dir': '/run/manage-linux/active',
    },
}
with open(cfg_path, 'w') as f:
    json.dump(cfg, f, indent=2)
    f.write('\n')
os.chmod(cfg_path, 0o600)
print('config written', cfg_path)
