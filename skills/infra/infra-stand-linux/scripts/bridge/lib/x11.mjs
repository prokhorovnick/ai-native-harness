import fs from 'node:fs';

function shQuote(value) {
  return "'" + String(value).replace(/'/g, "'\\''") + "'";
}

const BUTTONS = { left: 1, middle: 2, right: 3 };
const SCROLL_BUTTONS = { up: 4, down: 5, left: 6, right: 7 };

export function createX11({ ssh }) {
  let queue = Promise.resolve();

  // All screen/input operations are strictly sequential across the process.
  function serialize(fn) {
    const p = queue.then(fn, fn);
    queue = p.then(() => undefined, () => undefined);
    return p;
  }

  async function runX(body, { timeoutMs = 30000, useWrapper = true } = {}) {
    const script = `manage-linux-x bash <<'__MANAGE_X__'\n${body}\n__MANAGE_X__\n`;
    return ssh.run(script, { timeoutMs, useWrapper });
  }

  async function requireOk(r, label) {
    if (!r || r.timedOut) throw new Error(`${label}: timed out`);
    if (r.code !== 0) throw new Error(`${label}: ${(r.stderr || r.stdout || `exit ${r.code}`).slice(0, 500)}`);
    return r.stdout;
  }

  function parseWindows(text) {
    const out = [];
    for (const line of String(text || '').split('\n')) {
      const t = line.trim();
      if (!t) continue;
      const parts = t.split(/\s+/);
      // wmctrl -l -G -p -x:
      // id desktop pid x y width height class host title...
      if (parts.length < 9) continue;
      const [id, desktop, pid, x, y, w, h, wclass, host, ...title] = parts;
      if (!/^0x[0-9a-f]+$/i.test(id)) continue;
      out.push({
        id,
        desktop: Number(desktop),
        pid: Number(pid),
        x: Number(x), y: Number(y), width: Number(w), height: Number(h),
        class: wclass,
        host,
        title: title.join(' '),
      });
    }
    return out;
  }

  async function listWindowsRaw(timeoutMs = 15000) {
    const r = await runX('wmctrl -l -G -p -x', { timeoutMs, useWrapper: false });
    if (r.timedOut) throw new Error('wmctrl list timed out');
    if (r.code !== 0) throw new Error(`wmctrl list failed: ${(r.stderr || r.stdout).slice(0, 300)}`);
    return parseWindows(r.stdout);
  }

  async function screenInfo(timeoutMs = 20000) {
    const body = [
      'echo __DPY__',
      'xdpyinfo | grep -E "name of display|dimensions:|depth of root window"',
      'echo __WM__',
      'wmctrl -m',
      'echo __WIN__',
      'wmctrl -l -G -p -x',
    ].join('\n');
    const r = await runX(body, { timeoutMs, useWrapper: false });
    const out = await requireOk(r, 'screen_info');
    const dpy = out.split('__DPY__')[1]?.split('__WM__')[0] || '';
    const wm = out.split('__WM__')[1]?.split('__WIN__')[0] || '';
    const winRaw = out.split('__WIN__')[1] || '';
    const dim = dpy.match(/dimensions:\s+(\d+)x(\d+) pixels/);
    const depth = dpy.match(/depth of root window:\s+(\d+)\s+planes/);
    const display = dpy.match(/name of display:\s+(\S+)/);
    const wmName = wm.match(/^Name:\s*(.+)$/m);
    const windows = parseWindows(winRaw);
    return {
      display: display ? display[1] : null,
      width: dim ? Number(dim[1]) : null,
      height: dim ? Number(dim[2]) : null,
      depth: depth ? Number(depth[1]) : null,
      wm: wmName ? wmName[1].trim() : null,
      windows,
      window_count: windows.length,
    };
  }

  async function screenshot({ format = 'png', maxWidth = null, timeoutMs = 60000 } = {}) {
    const fmt = format === 'jpeg' || format === 'jpg' ? 'jpeg' : 'png';
    const mw = maxWidth ? Math.max(16, Math.trunc(Number(maxWidth))) : null;
    const body = [
      'tmp=$(mktemp /tmp/manage-linux-shot.XXXXXX.png)',
      'if ! maim -x "$tmp" 2>/dev/null; then import -window root "$tmp"; fi',
      'if [ "$(head -c 8 "$tmp" | wc -c)" = 0 ]; then echo "screenshot failed" >&2; rm -f "$tmp"; exit 1; fi',
      fmt === 'jpeg' ? 'convert "$tmp" -quality 85 "${tmp}.jpg" && mv "${tmp}.jpg" "$tmp"' : 'true',
      mw ? `mogrify -resize "${mw}x" "$tmp"` : 'true',
      'echo "META:$(identify -format "%wx%h" "$tmp") $fmt"',
      'base64 -w0 "$tmp"',
      'echo',
      'rm -f "$tmp"',
    ].join('\n');
    const r = await runX(body, { timeoutMs, useWrapper: false });
    const out = await requireOk(r, 'screenshot');
    const lines = out.trim().split('\n');
    const metaLine = lines.find((l) => l.startsWith('META:')) || '';
    const b64 = lines.filter((l) => !l.startsWith('META:') && l.trim()).join('').trim();
    if (!b64) throw new Error('screenshot: empty image data');
    const buf = Buffer.from(b64, 'base64');
    if (buf.length > 2 * 1024 * 1024) throw new Error(`screenshot too large: ${buf.length} bytes (max 2 MB)`);
    const [w, h] = (metaLine.replace('META:', '').split(' ')[0] || 'x').split('x').map((n) => Number(n));
    return { buffer: buf, base64: buf.toString('base64'), mime: fmt === 'jpeg' ? 'image/jpeg' : 'image/png', width: w, height: h, format: fmt };
  }

  async function click({ x, y, button = 'left', clicks = 1, modifiers = null, timeoutMs = 20000 }) {
    const b = BUTTONS[button] || 1;
    const mods = Array.isArray(modifiers) ? modifiers : (modifiers ? String(modifiers).split(/[+,]/).map((s) => s.trim()).filter(Boolean) : []);
    const parts = [];
    for (const m of mods) parts.push(`keydown ${shQuote(m)}`);
    parts.push(`mousemove --sync ${Math.trunc(x)} ${Math.trunc(y)}`);
    parts.push(`click --repeat ${Math.max(1, Math.min(3, Math.trunc(clicks || 1)))} --delay 80 ${b}`);
    for (const m of [...mods].reverse()) parts.push(`keyup ${shQuote(m)}`);
    const r = await runX(`xdotool ${parts.join(' ')}`, { timeoutMs });
    await requireOk(r, 'click');
    return { x: Math.trunc(x), y: Math.trunc(y), button, clicks: Math.max(1, Math.min(3, Math.trunc(clicks || 1))), modifiers: mods };
  }

  async function move({ x, y, timeoutMs = 20000 }) {
    const r = await runX(`xdotool mousemove --sync ${Math.trunc(x)} ${Math.trunc(y)}`, { timeoutMs });
    await requireOk(r, 'move');
    return { x: Math.trunc(x), y: Math.trunc(y) };
  }

  async function drag({ x1, y1, x2, y2, button = 'left', timeoutMs = 30000 }) {
    const b = BUTTONS[button] || 1;
    const ax1 = Math.trunc(x1), ay1 = Math.trunc(y1), ax2 = Math.trunc(x2), ay2 = Math.trunc(y2);
    const steps = 12;
    const cmds = [`xdotool mousemove --sync ${ax1} ${ay1}`, 'sleep 0.15', `xdotool mousedown ${b}`, 'sleep 0.1'];
    for (let i = 1; i <= steps; i++) {
      const xi = Math.round(ax1 + ((ax2 - ax1) * i) / steps);
      const yi = Math.round(ay1 + ((ay2 - ay1) * i) / steps);
      cmds.push(`xdotool mousemove --sync ${xi} ${yi}`, 'sleep 0.03');
    }
    cmds.push('sleep 0.1', `xdotool mouseup ${b}`);
    const r = await runX(cmds.join('\n'), { timeoutMs });
    await requireOk(r, 'drag');
    return { from: { x: ax1, y: ay1 }, to: { x: ax2, y: ay2 }, button };
  }

  async function scroll({ x, y, direction = 'down', amount = 1, timeoutMs = 20000 }) {
    const b = SCROLL_BUTTONS[direction] || 5;
    const n = Math.max(1, Math.min(100, Math.trunc(Number(amount) || 1)));
    const r = await runX(`xdotool mousemove --sync ${Math.trunc(x)} ${Math.trunc(y)} click --repeat ${n} --delay 40 ${b}`, { timeoutMs });
    await requireOk(r, 'scroll');
    return { x: Math.trunc(x), y: Math.trunc(y), direction, amount: n };
  }

  async function type({ text, delayMs = 20, method = 'keys', timeoutMs = 120000 }) {
    const value = String(text ?? '');
    const b64 = Buffer.from(value, 'utf8').toString('base64');
    const delay = Math.max(0, Math.min(1000, Math.trunc(Number(delayMs) || 0)));
    let body;
    if (method === 'clipboard') {
      body = [
        `printf '%s' ${shQuote(b64)} | base64 -d | xclip -selection clipboard -loops 1 >/dev/null 2>&1 &`,
        'sleep 0.3',
        'xdotool key --clearmodifiers ctrl+v',
        'sleep 0.1',
      ].join('\n');
    } else {
      body = [
        `TEXT=$(printf '%s' ${shQuote(b64)} | base64 -d)`,
        `xdotool type --delay ${delay} --clearmodifiers -- "$TEXT"`,
      ].join('\n');
    }
    const r = await runX(body, { timeoutMs });
    await requireOk(r, 'type');
    return { chars: [...value].length, method: method === 'clipboard' ? 'clipboard' : 'keys', delay_ms: delay };
  }

  async function key({ keys, repeat = 1, timeoutMs = 30000 }) {
    const n = Math.max(1, Math.min(100, Math.trunc(Number(repeat) || 1)));
    const r = await runX(`xdotool key --repeat ${n} --delay 12 --clearmodifiers ${shQuote(keys)}`, { timeoutMs });
    await requireOk(r, 'key');
    return { keys: String(keys), repeat: n };
  }

  async function resolveWindow({ id = null, title = null, timeoutMs = 15000 }) {
    if (id) {
      let wid = String(id).trim();
      if (!wid.startsWith('0x')) {
        const n = Number(wid);
        if (Number.isFinite(n)) wid = '0x' + n.toString(16).padStart(8, '0');
      }
      return { id: wid, title: null };
    }
    if (!title) throw new Error('windows: требуется id или title');
    const wins = await listWindowsRaw(timeoutMs);
    const needle = String(title);
    let found = wins.find((w) => w.title === needle);
    if (!found) found = wins.find((w) => w.title.toLowerCase().includes(needle.toLowerCase()));
    if (!found) {
      try {
        const re = new RegExp(needle, 'i');
        found = wins.find((w) => re.test(w.title));
      } catch { /* not a regex */ }
    }
    if (!found) throw new Error(`окно не найдено по title=${JSON.stringify(needle)}; открытые: ${wins.map((w) => w.title).join(' | ')}`);
    return found;
  }

  async function windows({ action, id = null, title = null, x, y, w, h, timeoutMs = 30000 }) {
    if (action === 'list') {
      const wins = await listWindowsRaw(timeoutMs);
      return { count: wins.length, windows: wins };
    }
    const win = await resolveWindow({ id, title, timeoutMs });
    if (action === 'focus') {
      const r = await runX(`wmctrl -i -a ${shQuote(win.id)}`, { timeoutMs });
      await requireOk(r, 'windows focus');
      await new Promise((res) => setTimeout(res, 200));
      const active = await runX('xdotool getactivewindow getwindowname 2>/dev/null || true', { timeoutMs: 10000 });
      return { focused: win.id, active_title: (active.stdout || '').trim() || win.title || null };
    }
    if (action === 'close') {
      const r = await runX(`wmctrl -i -c ${shQuote(win.id)}`, { timeoutMs });
      await requireOk(r, 'windows close');
      return { closed: win.id, title: win.title };
    }
    if (action === 'geometry') {
      const nx = Math.trunc(Number(x));
      const ny = Math.trunc(Number(y));
      const nw = Math.trunc(Number(w));
      const nh = Math.trunc(Number(h));
      if (![nx, ny, nw, nh].every(Number.isFinite)) throw new Error('windows geometry: нужны x, y, w, h');
      const r = await runX(`wmctrl -i -r ${shQuote(win.id)} -e 0,${nx},${ny},${nw},${nh}`, { timeoutMs });
      await requireOk(r, 'windows geometry');
      await new Promise((res) => setTimeout(res, 250));
      const wins = await listWindowsRaw(timeoutMs);
      const after = wins.find((v) => v.id.toLowerCase() === win.id.toLowerCase()) || null;
      return { id: win.id, geometry: after ? { x: after.x, y: after.y, width: after.width, height: after.height } : { x: nx, y: ny, width: nw, height: nh } };
    }
    throw new Error(`windows: неизвестное действие ${action}`);
  }

  async function launchApp({ command, args = [], timeoutMs = 20000 }) {
    const cmdline = [command, ...(Array.isArray(args) ? args : [])].map((v) => shQuote(v)).join(' ');
    const body = [
      'mkdir -p /home/tester/.manage-linux',
      'cd /home/tester/work 2>/dev/null || true',
      `setsid nohup bash -c ${shQuote('exec ' + cmdline)} >> /home/tester/.manage-linux/app.log 2>&1 < /dev/null &`,
      'echo $!',
    ].join('\n');
    const r = await runX(body, { timeoutMs, useWrapper: true });
    const out = await requireOk(r, 'app launch');
    const pid = Number((out.trim().split('\n').pop() || '').trim());
    return { pid: Number.isFinite(pid) ? pid : null, command, args };
  }

  async function listApps({ timeoutMs = 20000 } = {}) {
    const r = await ssh.run('ps -u tester -o pid=,comm=,args= --sort=pid', { timeoutMs, useWrapper: false });
    const out = await requireOk(r, 'app list');
    const processes = [];
    for (const line of out.split('\n')) {
      const t = line.trim();
      if (!t) continue;
      const m = t.match(/^(\d+)\s+(\S+)\s+(.*)$/);
      if (!m) continue;
      processes.push({ pid: Number(m[1]), name: m[2], command: m[3] });
    }
    return { count: processes.length, processes };
  }

  async function killApp({ id = null, name = null, timeoutMs = 20000 }) {
    if (id !== null && id !== undefined) {
      const pid = Math.trunc(Number(id));
      if (!Number.isFinite(pid) || pid <= 1) throw new Error('app kill: некорректный id');
      const r = await ssh.run(`kill -TERM ${pid} 2>&1 || true; sleep 0.3; kill -0 ${pid} 2>/dev/null && kill -KILL ${pid}; true`, { timeoutMs, useWrapper: false });
      await requireOk(r, 'app kill');
      return { killed: { pid } };
    }
    if (!name) throw new Error('app kill: нужен id или name');
    const r = await ssh.run(`pkill -TERM -u tester -x ${shQuote(String(name))}; rc=$?; sleep 0.3; pkill -KILL -u tester -x ${shQuote(String(name))} 2>/dev/null || true; exit $rc`, { timeoutMs, useWrapper: false });
    if (r.code !== 0) throw new Error(`app kill: процесс ${name} не найден`);
    return { killed: { name: String(name) } };
  }

  return {
    serialize,
    runX,
    screenInfo,
    screenshot,
    click: (p) => serialize(() => click(p)),
    move: (p) => serialize(() => move(p)),
    drag: (p) => serialize(() => drag(p)),
    scroll: (p) => serialize(() => scroll(p)),
    type: (p) => serialize(() => type(p)),
    key: (p) => serialize(() => key(p)),
    windows: (p) => serialize(() => windows(p)),
    launchApp: (p) => serialize(() => launchApp(p)),
    listApps: (p) => serialize(() => listApps(p)),
    killApp: (p) => serialize(() => killApp(p)),
    listWindowsRaw,
    resolveWindow,
  };
}

export default createX11;
