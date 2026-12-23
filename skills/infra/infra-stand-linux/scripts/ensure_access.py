#!/usr/bin/env python3
"""Create (idempotently) the linux-vm security group, the port and the Nova keypair.

Usage:
  ensure_access.py --sg linux-vm --office-ip 31.57.19.181 --keypair linux-vm \
      --key-file ~/.config/manage-linux/id_ed25519.pub --port-name broker-vm-linux
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import os_cloud as oc  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument('--sg', default='linux-vm')
ap.add_argument('--office-ip', default='31.57.19.181')
ap.add_argument('--keypair', default='linux-vm')
ap.add_argument('--key-file', default=os.path.expanduser('~/.config/manage-linux/id_ed25519.pub'))
ap.add_argument('--network', default='Internet-18')
ap.add_argument('--port-name', default='broker-vm-linux')
args = ap.parse_args()

office = args.office_ip if '/' in args.office_ip else args.office_ip + '/32'
sgs = oc.call('GET', 'network', '/v2.0/security-groups')['security_groups']
sg = next((g for g in sgs if g['name'] == args.sg), None)
if not sg:
    sg = oc.call('POST', 'network', '/v2.0/security-groups', {
        'security_group': {'name': args.sg, 'description': 'Linux desktop test VM: SSH/ICMP only from the office server'}
    })['security_group']
    print('sg created', sg['id'])
else:
    print('sg exists', sg['id'])
gid = sg['id']

rules = [
    {'direction': 'ingress', 'ethertype': 'IPv4', 'remote_ip_prefix': office, 'protocol': 'tcp', 'port_range_min': 22, 'port_range_max': 22},
    {'direction': 'ingress', 'ethertype': 'IPv4', 'remote_ip_prefix': office, 'protocol': 'icmp'},
]
for r in rules:
    body = {'security_group_rule': dict(security_group_id=gid, **r)}
    try:
        oc.call('POST', 'network', '/v2.0/security-group-rules', body)
        print('rule added', r.get('port_range_min') or r['protocol'], r['remote_ip_prefix'])
    except RuntimeError as e:
        if '409' in str(e) or 'already exists' in str(e):
            print('rule exists', r.get('port_range_min') or r['protocol'], r['remote_ip_prefix'])
        else:
            raise

pub = open(os.path.expanduser(args.key_file)).read().strip()
kps = oc.call('GET', 'compute', '/os-keypairs')['keypairs']
if any(k['keypair']['name'] == args.keypair for k in kps):
    print('keypair exists', args.keypair)
else:
    r = oc.call('POST', 'compute', '/os-keypairs', {'keypair': {'name': args.keypair, 'public_key': pub}})
    print('keypair created', r['keypair']['name'], r['keypair'].get('fingerprint'))

net = next(n for n in oc.call('GET', 'network', '/v2.0/networks')['networks'] if n['name'] == args.network)
ports = oc.call('GET', 'network', '/v2.0/ports')['ports']
port = next((p for p in ports if p.get('name') == args.port_name and p['network_id'] == net['id']), None)
if not port:
    port = oc.call('POST', 'network', '/v2.0/ports', {
        'port': {'name': args.port_name, 'network_id': net['id'], 'security_groups': [gid]}
    })['port']
    print('port created', port['id'])
else:
    print('port exists', port['id'])
ip = next(fi['ip_address'] for fi in port['fixed_ips'] if ':' not in fi['ip_address'])
print('port', port['id'], 'ip', ip)
