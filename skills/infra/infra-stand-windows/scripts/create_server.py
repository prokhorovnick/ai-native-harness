#!/usr/bin/env python3
"""Create the Windows test VM (Neutron port + Nova server from the WinPE image) in CloudCore.

Working CloudCore path (see references/deploy.md):
  imageRef = win11-iot-ltsc-2024-pe (qcow2 WinPE image with curl/run.cmd/OEM/autounattend.xml)
  no Cinder volumes and no CD-ROM block devices (Cinder is broken and Nova local BDM is not supported here).
  The PE image downloads install.wim from a temporary HTTP server, partitions the local disk and applies it.

Usage:
  create_server.py --name broker-vm-windows --network Internet-18 --flavor skyhost.vds-8 \
      --pe-image win11-iot-ltsc-2024-pe --sg windows-vm --keypair windows-vm \
      --config-out ~/.config/manage-windows/config.json

The PE image must have properties: os_type=windows, hw_firmware_type=bios, hw_vif_model=e1000e,
architecture=x86_64 (WinPE has no e1000 driver; Windows 11 has built-in e1000e).
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import os_cloud as oc  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument('--name', required=True)
ap.add_argument('--network', required=True)
ap.add_argument('--flavor', default='skyhost.vds-8')
ap.add_argument('--pe-image', default='win11-iot-ltsc-2024-pe',
                help='Glance image with the WinPE boot image (qcow2), used as imageRef')
ap.add_argument('--sg', default='windows-vm')
ap.add_argument('--keypair', default='windows-vm')
ap.add_argument('--idle-minutes', type=int, default=30)
ap.add_argument('--config-out', default=os.path.expanduser('~/.config/manage-windows/config.json'))
args = ap.parse_args()

servers = oc.call('GET', 'compute', '/servers/detail')['servers']
# Удалённый сервер (DELETED) остаётся в списке Nova какое-то время и не мешает создать новый с тем же именем.
existing = [s for s in servers if s['name'] == args.name and s.get('status') != 'DELETED']
if existing:
    s = existing[0]
    print('server exists:', s['id'], s['status'], s['addresses'])
    sys.exit(0)

flavor = next(f for f in oc.call('GET', 'compute', '/flavors/detail')['flavors'] if f['name'] == args.flavor)
net = next(n for n in oc.call('GET', 'network', '/v2.0/networks')['networks'] if n['name'] == args.network)
sg = next(g for g in oc.call('GET', 'network', '/v2.0/security-groups')['security_groups'] if g['name'] == args.sg)
imgs = oc.call('GET', 'image', '/v2/images?limit=500')['images']


def img_by_name(nm):
    m = [i for i in imgs if i.get('name') == nm and i['status'] == 'active']
    if not m:
        raise SystemExit('image not active/found: ' + nm)
    return m[0]


pe = img_by_name(args.pe_image)
props = {k: pe.get(k) for k in ('os_type', 'hw_firmware_type', 'hw_vif_model', 'hw_disk_bus', 'architecture')}
print('pe image:', pe['id'], props)
if props.get('hw_vif_model') != 'e1000e':
    raise SystemExit('pe image must have hw_vif_model=e1000e (WinPE has no e1000 driver): ' + str(props.get('hw_vif_model')))
if props.get('hw_firmware_type') != 'bios':
    raise SystemExit('pe image must have hw_firmware_type=bios: ' + str(props.get('hw_firmware_type')))
if props.get('hw_disk_bus') != 'sata':
    # Без шины SATA диск подключается как virtio, а в WinPE нет драйвера virtio: «There are no fixed disks to show».
    raise SystemExit('pe image must have hw_disk_bus=sata: ' + str(props.get('hw_disk_bus')))

ports = oc.call('GET', 'network', '/v2.0/ports')['ports']
port = next((p for p in ports if p.get('name') == args.name and p['network_id'] == net['id']), None)
if not port:
    port = oc.call('POST', 'network', '/v2.0/ports', {'port': {'name': args.name, 'network_id': net['id'], 'security_groups': [sg['id']]}})['port']
    print('port created', port['id'])
else:
    print('port exists', port['id'])
ip = next(fi['ip_address'] for fi in port['fixed_ips'] if ':' not in fi['ip_address'])
print('ip:', ip)

req = {
    'server': {
        'name': args.name,
        'flavorRef': flavor['id'],
        'imageRef': pe['id'],
        'key_name': args.keypair,
        'networks': [{'port': port['id']}],
        'metadata': {'managed_by': 'manage-windows'},
    }
}
srv = oc.call('POST', 'compute', '/servers', req)['server']
print('server created', srv['id'])
for _ in range(72):
    time.sleep(5)
    s = oc.call('GET', 'compute', '/servers/' + srv['id'])['server']
    print('status', s['status'])
    if s['status'] in ('ACTIVE', 'ERROR'):
        break

cfg_path = os.path.expanduser(args.config_out)
os.makedirs(os.path.dirname(cfg_path), exist_ok=True)
cfg = {}
if os.path.exists(cfg_path):
    try:
        cfg = json.load(open(cfg_path))
    except Exception:  # noqa: BLE001
        cfg = {}
cfg.update({
    'server_id': srv['id'],
    'name': args.name,
    'ip': ip,
    'mcp_url': f'http://{ip}:8000/mcp',
    'os_region': oc.secrets().get('os_region', 'ru-central'),
    'idle_minutes': args.idle_minutes,
    'start_timeout_seconds': 300,
    'tool_timeout_ms': 3600000,
    'ssh': {'host': ip, 'port': 22, 'user': 'tester', 'key': os.path.expanduser('~/.config/manage-windows/id_ed25519')},
})
with open(cfg_path, 'w') as f:
    json.dump(cfg, f, indent=1)
os.chmod(cfg_path, 0o600)
print('config written', cfg_path)
print(json.dumps(cfg, indent=1))
