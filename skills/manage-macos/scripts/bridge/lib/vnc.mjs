import net from 'node:net';
import fs from 'node:fs';
import { connect, Framebuffer, buttons, keysyms, keysymFromChar } from 'rfb2';
import { PNG } from 'pngjs';

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function log(...a) {
  process.stderr.write(`[manage-macos ${new Date().toISOString()}] ${a.join(' ')}\n`);
}

const SHIFTED = {
  '!': '1', '@': '2', '#': '3', '$': '4', '%': '5', '^': '6', '&': '7', '*': '8', '(': '9', ')': '0',
  '_': '-', '+': '=', '{': '[', '}': ']', '|': '\\', ':': ';', '"': "'", '<': ',', '>': '.', '?': '/', '~': '`',
};

const KEYMAP = {
  enter: keysyms.Return,
  return: keysyms.Return,
  escape: keysyms.Escape,
  esc: keysyms.Escape,
  tab: keysyms.Tab,
  space: keysyms.Space,
  backspace: keysyms.BackSpace,
  delete: keysyms.Delete,
  insert: keysyms.Insert,
  home: keysyms.Home,
  end: keysyms.End,
  pageup: keysyms.PageUp,
  pagedown: keysyms.PageDown,
  up: keysyms.Up,
  down: keysyms.Down,
  left: keysyms.Left,
  right: keysyms.Right,
  f1: keysyms.F1, f2: keysyms.F2, f3: keysyms.F3, f4: keysyms.F4,
  f5: keysyms.F5, f6: keysyms.F6, f7: keysyms.F7, f8: keysyms.F8,
  f9: keysyms.F9, f10: keysyms.F10, f11: keysyms.F11, f12: keysyms.F12,
  cmd: keysyms.MetaLeft,
  command: keysyms.MetaLeft,
  meta: keysyms.MetaLeft,
  super: keysyms.MetaLeft,
  option: keysyms.AltLeft,
  alt: keysyms.AltLeft,
  ctrl: keysyms.ControlLeft,
  control: keysyms.ControlLeft,
  shift: keysyms.ShiftLeft,
};

function resolveKey(name) {
  const n = String(name).toLowerCase();
  if (KEYMAP[n]) return KEYMAP[n];
  if (n.length === 1) return keysymFromChar(n);
  throw new Error(`unknown key: ${name}`);
}

async function tcpOpen(host, port, timeoutMs = 3000) {
  return new Promise((resolve) => {
    const sock = net.connect({ host, port });
    let done = false;
    const finish = (ok) => {
      if (done) return;
      done = true;
      try { sock.destroy(); } catch { /* ignore */ }
      resolve(ok);
    };
    sock.setTimeout(timeoutMs);
    sock.once('connect', () => finish(true));
    sock.once('timeout', () => finish(false));
    sock.once('error', () => finish(false));
  });
}

export function createVnc({ config, secrets }) {
  const vc = config.vnc || {};
  const host = vc.host || config.ip;
  const port = Number(vc.port || 5900);
  const username = vc.username || config.ssh?.user || 'tester';
  const password = secrets.tester_password;

  let client = null;
  let fb = null;
  let queue = Promise.resolve();

  function serial(fn) {
    const p = queue.then(fn, fn);
    queue = p.catch(() => {});
    return p;
  }

  function waitUpdate(c, timeoutMs = 10000) {
    return new Promise((resolve, reject) => {
      let done = false;
      const timer = setTimeout(() => {
        if (done) return;
        done = true;
        c.off('update', onUpdate);
        c.off('close', onClose);
        reject(new Error('timeout waiting for VNC framebuffer update'));
      }, timeoutMs);
      const onUpdate = () => {
        if (done) return;
        done = true;
        clearTimeout(timer);
        c.off('close', onClose);
        resolve();
      };
      const onClose = () => {
        if (done) return;
        done = true;
        clearTimeout(timer);
        c.off('update', onUpdate);
        reject(new Error('VNC connection closed while waiting for update'));
      };
      c.once('update', onUpdate);
      c.once('close', onClose);
    });
  }

  async function ensureConnected() {
    if (client && !client.closed) return client;
    let c;
    try {
      c = await connect({
        host,
        port,
        username,
        password,
        autoUpdate: true,
        initialUpdate: false,
        timeout: 10000,
      });
    } catch (e) {
      throw new Error(`VNC connect failed (${host}:${port}): ${e?.message || e}`);
    }
    const f = Framebuffer.attach(c);
    try {
      const first = waitUpdate(c, 10000);
      c.requestUpdate(false);
      await first;
    } catch (e) {
      try { await c.close(); } catch { /* ignore */ }
      throw new Error(`VNC first frame failed (${host}:${port}): ${e?.message || e}`);
    }
    client = c;
    fb = f;
    c.on('close', () => {
      if (client === c) {
        client = null;
        fb = null;
      }
    });
    c.on('error', (e) => log('vnc error:', e?.message || e));
    return client;
  }

  async function withVnc(fn) {
    return serial(async () => {
      const c = await ensureConnected();
      return await fn(c, fb);
    });
  }

  async function sendCombo(c, combo) {
    const parts = String(combo).toLowerCase().split('+').map((s) => s.trim()).filter(Boolean);
    if (!parts.length) throw new Error('empty key combination');
    const last = parts[parts.length - 1];
    const mods = parts.slice(0, -1).map(resolveKey);
    const key = resolveKey(last);
    for (const m of mods) {
      c.keyEvent(m, true);
      await sleep(20);
    }
    c.keyEvent(key, true);
    await sleep(30);
    c.keyEvent(key, false);
    for (const m of mods.reverse()) {
      await sleep(20);
      c.keyEvent(m, false);
    }
  }

  async function typeTextImpl(c, text) {
    const s = String(text);
    const chars = [...s];
    const nonLatin = chars.some((ch) => ch.codePointAt(0) > 0xff);
    if (nonLatin) {
      if (!(c.supports?.extendedClipboard || c.supports?.unicodeClipboard)) {
        throw new Error('VNC server does not support extended clipboard; cannot type non-Latin-1 text');
      }
      c.updateClipboard(s);
      await sleep(100);
      await sendCombo(c, 'cmd+v');
      return chars.length;
    }
    for (const ch of chars) {
      if (ch === '\n') {
        c.keyEvent(keysyms.Return, true);
        await sleep(20);
        c.keyEvent(keysyms.Return, false);
        await sleep(15);
        continue;
      }
      if (ch === '\t') {
        c.keyEvent(keysyms.Tab, true);
        await sleep(20);
        c.keyEvent(keysyms.Tab, false);
        await sleep(15);
        continue;
      }
      if (ch === '\r') continue;
      const code = ch.codePointAt(0);
      if (code < 32 || code > 126 && code > 255) throw new Error(`unsupported character U+${code.toString(16)}`);
      let base = ch;
      let shift = false;
      if (/[A-Z]/.test(ch)) { base = ch.toLowerCase(); shift = true; }
      else if (SHIFTED[ch]) { base = SHIFTED[ch]; shift = true; }
      const ks = keysymFromChar(base);
      if (shift) {
        c.keyEvent(keysyms.ShiftLeft, true);
        await sleep(15);
      }
      c.keyEvent(ks, true);
      await sleep(15);
      c.keyEvent(ks, false);
      if (shift) {
        await sleep(10);
        c.keyEvent(keysyms.ShiftLeft, false);
      }
      await sleep(10);
    }
    return chars.length;
  }

  async function screenshot(path = null) {
    return withVnc(async (c, f) => {
      const first = waitUpdate(c, 5000);
      c.requestUpdate(false);
      await first;
      const rgba = Buffer.from(f.toRgba());
      const png = new PNG({ width: f.width, height: f.height });
      rgba.copy(png.data);
      const buf = PNG.sync.write(png);
      let bytes = null;
      if (path) {
        fs.writeFileSync(path, buf);
        bytes = buf.length;
      }
      return { buffer: buf, width: f.width, height: f.height, path, bytes };
    });
  }

  async function click(x, y, button = 'left', clicks = 1) {
    const b = buttons[button];
    if (!b) throw new Error(`unknown mouse button: ${button}`);
    return withVnc(async (c) => {
      const n = clicks === 2 ? 2 : 1;
      for (let i = 0; i < n; i++) {
        c.pointerEvent(x, y, b);
        await sleep(60);
        c.pointerEvent(x, y, 0);
        await sleep(80);
      }
      return { x, y, button, clicks: n };
    });
  }

  async function typeText(text) {
    return withVnc(async (c) => typeTextImpl(c, text));
  }

  async function key(combo) {
    return withVnc(async (c) => {
      await sendCombo(c, combo);
      return combo;
    });
  }

  async function scroll(x, y, direction, amount = 1) {
    const map = {
      up: buttons.wheelUp,
      down: buttons.wheelDown,
      left: buttons.wheelLeft,
      right: buttons.wheelRight,
    };
    const mask = map[direction];
    if (!mask) throw new Error(`unknown scroll direction: ${direction}`);
    return withVnc(async (c) => {
      const n = Math.max(1, Number(amount) || 1);
      for (let i = 0; i < n; i++) {
        c.pointerEvent(x, y, mask);
        await sleep(30);
        c.pointerEvent(x, y, 0);
        await sleep(30);
      }
      return { x, y, direction, amount: n };
    });
  }

  function isConnected() {
    return !!(client && !client.closed);
  }

  async function close() {
    const c = client;
    client = null;
    fb = null;
    if (c) {
      try { await c.close(); } catch { /* ignore */ }
    }
  }

  return { host, port, username, tcpReady: (ms) => tcpOpen(host, port, ms), ensureConnected, screenshot, click, typeText, key, scroll, isConnected, close };
}

export default createVnc;
