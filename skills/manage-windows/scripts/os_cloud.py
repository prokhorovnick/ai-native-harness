#!/usr/bin/env python3
"""OpenStack (CloudCore/RocketCloud) helper for the manage-windows skill.

Credentials: ~/.config/manage-windows/secrets.json keys os_auth_url, os_username,
os_password, os_project_id (created at deployment, 0600). Values are never printed.

CLI:  os_cloud.py <service> <METHOD> <path> [json-body]
      service: compute | network | image | volumev3 | placement | identity
"""
import importlib.util
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

CFG_DIR = os.environ.get('MANAGE_WINDOWS_CONFIG_DIR') or os.path.join(os.path.expanduser('~'), '.config', 'manage-windows')
SECRETS = os.path.join(CFG_DIR, 'secrets.json')
STATE_DIR = os.environ.get('MANAGE_WINDOWS_STATE_DIR') or '/tmp/opencode'
TOKFILE = os.path.join(STATE_DIR, 'os_token.txt')
CATFILE = os.path.join(STATE_DIR, 'os_catalog.json')


def secrets():
    with open(SECRETS) as f:
        return json.load(f)


def _auth():
    s = secrets()
    url = s['os_auth_url'].rstrip('/') + '/auth/tokens'
    body = {
        'auth': {
            'identity': {
                'methods': ['password'],
                'password': {
                    'user': {
                        'name': s['os_username'],
                        'domain': {'name': s.get('os_user_domain', 'Default')},
                        'password': s['os_password'],
                    }
                },
            },
            'scope': {'project': {'id': s['os_project_id']}},
        }
    }
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={'Content-Type': 'application/json'}, method='POST')
    with urllib.request.urlopen(req, timeout=60) as r:
        tok = r.headers.get('X-Subject-Token')
        d = json.loads(r.read())
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(TOKFILE, 'w') as f:
        f.write(tok)
    with open(CATFILE, 'w') as f:
        json.dump({'expires': d['token']['expires_at'], 'catalog': d['token']['catalog']}, f)
    return tok


def token(force=False):
    if not force:
        try:
            t = open(TOKFILE).read().strip()
            c = json.load(open(CATFILE))
            exp = time.strftime('%Y-%m-%dT%H:%M:%S.000000Z', time.gmtime(time.time() + 600))
            if t and c.get('expires', '') > exp:
                return t
        except Exception:
            pass
    return _auth()


def catalog():
    token()
    with open(CATFILE) as f:
        return json.load(f)['catalog']


def endpoint(service_type, iface='public'):
    s = secrets()
    region = s.get('os_region', 'ru-central')
    for svc in catalog():
        if svc['type'] == service_type:
            eps = [e for e in svc['endpoints'] if e.get('interface') == iface]
            for e in eps:
                if (e.get('region') or e.get('region_id')) == region:
                    return e['url'].rstrip('/')
            if eps:
                return eps[0]['url'].rstrip('/')
    raise RuntimeError('no endpoint for ' + service_type)


def call(method, service_type, path, body=None, raw=False, timeout=120):
    url = endpoint(service_type) + path
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={'X-Auth-Token': token(), 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            b = r.read()
            if raw:
                return r.status, b
            return json.loads(b) if b else None
    except urllib.error.HTTPError as e:
        raise RuntimeError(f'{method} {service_type}{path} -> {e.code}: {e.read()[:600].decode(errors="replace")}')


if __name__ == '__main__':
    if len(sys.argv) < 4:
        print(__doc__)
        sys.exit(2)
    svc, method, path = sys.argv[1], sys.argv[2], sys.argv[3]
    body = json.loads(sys.argv[4]) if len(sys.argv) > 4 else None
    out = call(method, svc, path, body)
    print(json.dumps(out, ensure_ascii=False, indent=1))
