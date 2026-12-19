const OPENSTACK_TIMEOUT_MS = 20000;

function log(...a) {
  process.stderr.write(`[manage-linux ${new Date().toISOString()}] ${a.join(' ')}\n`);
}

export function createOpenStack({ config, secrets }) {
  let token = null;
  let tokenExpires = 0;
  let catalog = null;

  async function auth() {
    const body = {
      auth: {
        identity: {
          methods: ['password'],
          password: {
            user: {
              name: secrets.os_username,
              domain: { name: 'Default' },
              password: secrets.os_password,
            },
          },
        },
        scope: { project: { id: secrets.os_project_id } },
      },
    };
    const res = await fetch(secrets.os_auth_url.replace(/\/$/, '') + '/auth/tokens', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(OPENSTACK_TIMEOUT_MS),
    });
    if (!res.ok) {
      const text = await res.text();
      throw new Error(`keystone auth failed: HTTP ${res.status} ${text.slice(0, 300)}`);
    }
    token = res.headers.get('x-subject-token');
    const data = await res.json();
    tokenExpires = Date.parse(data.token.expires_at);
    catalog = data.token.catalog;
    log('openstack token ok');
  }

  async function getToken(force = false) {
    if (!force && token && Date.now() < tokenExpires - 60000) return token;
    await auth();
    return token;
  }

  function endpoint(serviceType) {
    if (!catalog) throw new Error('openstack catalog is not loaded');
    const svc = catalog.find((s) => s.type === serviceType);
    if (!svc) throw new Error('no service ' + serviceType);
    const eps = svc.endpoints.filter((e) => e.interface === 'public');
    const region = config.os_region || secrets.os_region || 'ru-central';
    const ep = eps.find((e) => (e.region || e.region_id) === region) || eps[0];
    if (!ep) throw new Error('no endpoint for ' + serviceType);
    return ep.url.replace(/\/$/, '');
  }

  async function call(method, serviceType, urlPath, body, timeoutMs = OPENSTACK_TIMEOUT_MS) {
    for (let attempt = 0; attempt < 2; attempt++) {
      const tok = await getToken(attempt > 0);
      const res = await fetch(endpoint(serviceType) + urlPath, {
        method,
        headers: { 'X-Auth-Token': tok, 'Content-Type': 'application/json' },
        body: body === undefined ? undefined : JSON.stringify(body),
        signal: AbortSignal.timeout(Math.max(1000, Math.min(timeoutMs, OPENSTACK_TIMEOUT_MS))),
      });
      if (res.status === 401 && attempt === 0) continue;
      const text = await res.text();
      if (!res.ok) {
        throw new Error(`${method} ${serviceType}${urlPath}: HTTP ${res.status} ${text.slice(0, 300)}`);
      }
      return text ? JSON.parse(text) : null;
    }
    throw new Error('openstack call failed');
  }

  async function getServer(timeoutMs) {
    const r = await call('GET', 'compute', `/servers/${config.server_id}`, undefined, timeoutMs);
    if (!r || !r.server) throw new Error(`server ${config.server_id} not found in Nova response`);
    return r.server;
  }

  async function serverAction(action, timeoutMs) {
    await call('POST', 'compute', `/servers/${config.server_id}/action`, { [action]: null }, timeoutMs);
  }

  return { call, getServer, serverAction };
}

export default createOpenStack;
