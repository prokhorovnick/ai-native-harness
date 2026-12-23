#!/usr/bin/env python3
"""Create (idempotently) the security group with restricted ports and the SSH keypair for a Windows VM.

Usage:
  ensure_access.py --sg windows-vm --office-ip 31.57.19.181 --keypair windows-vm \
      --key-file ~/.config/manage-windows/id_ed25519.pub [--open-rdp-from <ip/cidr> ...]

Rules created in the SG:
  ingress 22, 3389, 8000 (tcp) and icmp only from the office server IP;
  egress any.  Extra --open-rdp-from adds 3389 from an explicit address, never 0.0.0.0/0.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import os_cloud as oc  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument('--sg', default='windows-vm')
ap.add_argument('--office-ip', required=True, help='office server public IP (single address)')
ap.add_argument('--keypair', default='windows-vm')
ap.add_argument('--key-file', default=os.path.expanduser('~/.config/manage-windows/id_ed25519.pub'))
ap.add_argument('--open-rdp-from', action='append', default=[])
args = ap.parse_args()

office = args.office_ip if '/' in args.office_ip else args.office_ip + '/32'
sgs = oc.call('GET', 'network', '/v2.0/security-groups')['security_groups']
sg = next((g for g in sgs if g['name'] == args.sg), None)
if not sg:
    sg = oc.call('POST', 'network', '/v2.0/security-groups', {'security_group': {'name': args.sg, 'description': 'Windows test VM: RDP/SSH/MCP only from the office server'}})['security_group']
    print('sg created', sg['id'])
else:
    print('sg exists', sg['id'])
gid = sg['id']

rules = [
    {'direction': 'ingress', 'ethertype': 'IPv4', 'remote_ip_prefix': office, 'protocol': 'tcp', 'port_range_min': 22, 'port_range_max': 22},
    {'direction': 'ingress', 'ethertype': 'IPv4', 'remote_ip_prefix': office, 'protocol': 'tcp', 'port_range_min': 3389, 'port_range_max': 3389},
    {'direction': 'ingress', 'ethertype': 'IPv4', 'remote_ip_prefix': office, 'protocol': 'tcp', 'port_range_min': 8000, 'port_range_max': 8000},
    {'direction': 'ingress', 'ethertype': 'IPv4', 'remote_ip_prefix': office, 'protocol': 'icmp'},
]
for ip in args.open_rdp_from:
    if ip in ('0.0.0.0/0', '::/0'):
        raise SystemExit('refusing to open RDP to the whole internet')
    rules.append({'direction': 'ingress', 'ethertype': 'IPv4', 'remote_ip_prefix': ip if '/' in ip else ip + '/32', 'protocol': 'tcp', 'port_range_min': 3389, 'port_range_max': 3389})

sg = next(g for g in oc.call('GET', 'network', '/v2.0/security-groups')['security_groups'] if g['name'] == args.sg)
for r in rules:
    body = {'security_group_rule': dict(security_group_id=gid, **r)}
    try:
        oc.call('POST', 'network', '/v2.0/security-group-rules', body)
        print('rule added', r.get('port_range_min') or r.get('protocol'), r['remote_ip_prefix'])
    except RuntimeError as e:
        if '409' in str(e) or 'already exists' in str(e):
            print('rule exists', r.get('port_range_min') or r.get('protocol'), r['remote_ip_prefix'])
        else:
            raise

pub = open(os.path.expanduser(args.key_file)).read().strip()
kps = oc.call('GET', 'compute', '/os-keypairs')['keypairs']
if any(k['keypair']['name'] == args.keypair for k in kps):
    print('keypair exists', args.keypair)
else:
    r = oc.call('POST', 'compute', '/os-keypairs', {'keypair': {'name': args.keypair, 'public_key': pub}})
    print('keypair created', r['keypair']['name'], r['keypair'].get('fingerprint'))
