#!/usr/bin/env node
// Minimal RFB-over-WebSocket console for CloudCore noVNC proxy.
// Usage:
//   console.mjs capture <out.png>
//   console.mjs key <combo>
//   console.mjs type <text>
//   console.mjs type-file <файл>   (CONSOLE_TYPE_DELAY_MS, CONSOLE_SETTLE_MS)
//   console.mjs release             (отпустить shift/ctrl/alt/meta)
//   console.mjs type-secret <name>
//   console.mjs click <x> <y> [left|right|middle] [clicks]
//   console.mjs click-steps <x> <y> [шаг] [пауза мс] [left|right|middle] [clicks] [rel]
//   console.mjs scroll <x> <y> <нажатий> [up|down]
//   console.mjs wait <seconds>
// Env: MANAGE_MACOS_CONFIG_DIR (default ~/.config/manage-macos)
//      MANAGE_MACOS_SERVER_ID overrides config.server_id
import { readFileSync, writeFileSync, existsSync } from 'node:fs';
import { join } from 'node:path';
import { homedir } from 'node:os';
import WebSocket from 'ws';
import { PNG } from 'pngjs';

const CFG_DIR = process.env.MANAGE_MACOS_CONFIG_DIR || join(homedir(), '.config', 'manage-macos');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function loadJson(name) {
  return JSON.parse(readFileSync(join(CFG_DIR, name), 'utf8'));
}

async function getConsoleWsUrl() {
  const secrets = loadJson('secrets.json');
  const cfgPath = join(CFG_DIR, 'config.json');
  const cfg = existsSync(cfgPath) ? JSON.parse(readFileSync(cfgPath, 'utf8')) : {};
  const serverId = process.env.MANAGE_MACOS_SERVER_ID || cfg.server_id;
  if (!serverId) throw new Error('server_id not set (config.json or MANAGE_MACOS_SERVER_ID)');
  const authUrl = secrets.os_auth_url.replace(/\/$/, '') + '/auth/tokens';
  const body = {
    auth: {
      identity: { methods: ['password'], password: { user: { name: secrets.os_username, domain: { name: 'Default' }, password: secrets.os_password } } },
      scope: { project: { id: secrets.os_project_id } },
    },
  };
  const r = await fetch(authUrl, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  if (!r.ok) throw new Error('keystone auth failed ' + r.status);
  const token = r.headers.get('x-subject-token');
  const data = await r.json();
  const region = secrets.os_region || 'ru-central';
  let compute = null;
  for (const svc of data.token.catalog) {
    if (svc.type !== 'compute') continue;
    const eps = svc.endpoints.filter((e) => e.interface === 'public');
    const ep = eps.find((e) => (e.region || e.region_id) === region) || eps[0];
    if (ep) compute = ep.url.replace(/\/$/, '');
  }
  if (!compute) throw new Error('no compute endpoint');
  const res = await fetch(`${compute}/servers/${serverId}/action`, {
    method: 'POST',
    headers: { 'X-Auth-Token': token, 'Content-Type': 'application/json' },
    body: JSON.stringify({ 'os-getVNCConsole': { type: 'novnc' } }),
  });
  if (!res.ok) throw new Error('os-getVNCConsole failed ' + res.status + ' ' + (await res.text()).slice(0, 200));
  const j = await res.json();
  const u = new URL(j.console.url);
  const pathParam = u.searchParams.get('path') || '';
  const m = pathParam.match(/[?&]?token=([^&]+)/);
  if (!m) throw new Error('no console token in response');
  return `wss://horizon.rocketcloud.ru:6080/websockify?token=${encodeURIComponent(m[1])}`;
}

class ByteStream {
  constructor() { this.buf = Buffer.alloc(0); this.waiter = null; this.closed = false; }
  push(chunk) {
    this.buf = this.buf.length ? Buffer.concat([this.buf, chunk]) : chunk;
    if (this.waiter) { const w = this.waiter; this.waiter = null; w(); }
  }
  close() { this.closed = true; if (this.waiter) { const w = this.waiter; this.waiter = null; w(); } }
  async read(n, timeoutMs = 15000) {
    const deadline = Date.now() + timeoutMs;
    while (this.buf.length < n) {
      if (this.closed) throw new Error('connection closed while reading');
      const remain = deadline - Date.now();
      if (remain <= 0) throw new Error('timeout reading ' + n + ' bytes');
      await new Promise((resolve, reject) => {
        const t = setTimeout(() => { if (this.waiter === w) this.waiter = null; reject(new Error('timeout reading')); }, remain);
        const w = () => { clearTimeout(t); resolve(); };
        this.waiter = w;
      });
    }
    const out = this.buf.subarray(0, n);
    this.buf = this.buf.subarray(n);
    return out;
  }
}

const KEYMAP = {
  enter: 0xff0d, return: 0xff0d, escape: 0xff1b, esc: 0xff1b, tab: 0xff09,
  backspace: 0xff08, delete: 0xffff, space: 0x0020,
  up: 0xff52, down: 0xff54, left: 0xff51, right: 0xff53,
  home: 0xff50, end: 0xff57, pageup: 0xff55, pagedown: 0xff56,
  insert: 0xff63, f1: 0xffbe, f2: 0xffbf, f3: 0xffc0, f4: 0xffc1,
  f5: 0xffc2, f6: 0xffc3, f7: 0xffc4, f8: 0xffc5, f9: 0xffc6,
  f10: 0xffc7, f11: 0xffc8, f12: 0xffc9,
  ctrl: 0xffe3, control: 0xffe3, shift: 0xffe1, alt: 0xffe9, option: 0xffe9,
  meta: 0xffe7, cmd: 0xffeb, command: 0xffeb, super: 0xffeb,
};
const SHIFTED = {
  '!': '1', '@': '2', '#': '3', '$': '4', '%': '5', '^': '6', '&': '7', '*': '8', '(': '9', ')': '0',
  '_': '-', '+': '=', '{': '[', '}': ']', '|': '\\', ':': ';', '"': "'", '<': ',', '>': '.', '?': '/', '~': '`',
};


const CURSOR_WHITE = [[0,0],[0,1],[1,1],[0,2],[2,2],[0,3],[3,3],[0,4],[4,4],[0,5],[5,5],[0,6],[6,6],[0,7],[7,7],[0,8],[8,8],[0,9],[9,9],[0,10],[6,10],[7,10],[8,10],[9,10],[10,10],[0,11],[3,11],[0,12],[2,12],[7,12],[0,13],[1,13],[4,13],[0,14],[8,14],[5,15],[8,15],[6,16],[7,16]];
const CURSOR_DARK = [[0,0],[0,1],[1,1],[0,2],[1,2],[2,2],[0,3],[1,3],[2,3],[3,3],[0,4],[1,4],[2,4],[3,4],[4,4],[0,5],[1,5],[2,5],[3,5],[4,5],[5,5],[0,6],[1,6],[2,6],[3,6],[4,6],[5,6],[6,6],[0,7],[1,7],[2,7],[3,7],[4,7],[5,7],[6,7],[7,7],[0,8],[1,8],[2,8],[3,8],[4,8],[0,9],[1,9],[3,9],[4,9],[0,10],[4,10],[5,10],[4,11],[5,11],[5,12],[6,12],[5,13],[6,13]];
class Rfb {
  constructor(ws) {
    this.ws = ws;
    this.stream = new ByteStream();
    this.width = 0; this.height = 0;
    this.fb = null;
    this.updateDone = null;
    ws.on('message', (data) => this.stream.push(Buffer.isBuffer(data) ? data : Buffer.from(data)));
    ws.on('close', () => this.stream.close());
    ws.on('error', (e) => { this.wsError = e; });
  }
  send(buf) { this.ws.send(buf); }
  async handshake() {
    const banner = (await this.stream.read(12)).toString('latin1');
    if (!banner.startsWith('RFB ')) throw new Error('bad RFB banner');
    this.send(Buffer.from('RFB 003.008\n', 'latin1'));
    const nTypes = (await this.stream.read(1))[0];
    if (nTypes === 0) {
      const len = (await this.stream.read(4)).readUInt32BE(0);
      const reason = (await this.stream.read(len)).toString('utf8');
      throw new Error('RFB refused: ' + reason);
    }
    const types = await this.stream.read(nTypes);
    let chosen = 1;
    if (!types.includes(1)) chosen = types[0];
    if (chosen !== 1) throw new Error('unsupported RFB security type ' + chosen);
    this.send(Buffer.from([1]));
    const sec = await this.stream.read(4);
    const ok = sec.readUInt32BE(0);
    if (ok !== 0) throw new Error('RFB security result ' + ok);
    this.send(Buffer.from([1])); // ClientInit shared
    const head = await this.stream.read(4);
    this.width = head.readUInt16BE(0);
    this.height = head.readUInt16BE(2);
    await this.stream.read(16); // pixel format (we request our own below)
    const nameLen = (await this.stream.read(4)).readUInt32BE(0);
    await this.stream.read(nameLen);
    // SetPixelFormat: 32bpp, depth 24, little-endian, truecolor, max 255, shifts R16 G8 B0
    const pf = Buffer.from([0, 0, 0, 0, 32, 24, 0, 1, 0, 255, 0, 255, 0, 255, 16, 8, 0, 0, 0, 0]);
    this.send(pf);
    // SetEncodings: Raw only
    const se = Buffer.alloc(8);
    se[0] = 2; se.writeUInt16BE(1, 2); se.writeInt32BE(0, 4);
    this.send(se);
    this.fb = Buffer.alloc(this.width * this.height * 4);
    for (let i = 3; i < this.fb.length; i += 4) this.fb[i] = 255;
  }
  requestFull() {
    const b = Buffer.alloc(10);
    b[0] = 3; b[1] = 0;
    b.writeUInt16BE(0, 2); b.writeUInt16BE(0, 4);
    b.writeUInt16BE(this.width, 6); b.writeUInt16BE(this.height, 8);
    this.send(b);
  }
  async readMessage(timeoutMs = 15000) {
    const t = await this.stream.read(1, timeoutMs);
    const type = t[0];
    if (type === 0) {
      const h = await this.stream.read(3);
      const nRects = h.readUInt16BE(1);
      for (let i = 0; i < nRects; i++) {
        const r = await this.stream.read(12);
        const x = r.readUInt16BE(0), y = r.readUInt16BE(2);
        const w = r.readUInt16BE(4), hh = r.readUInt16BE(6);
        const enc = r.readInt32BE(8);
        if (enc === 0) {
          const data = await this.stream.read(w * hh * 4);
          for (let yy = 0; yy < hh; yy++) {
            const dstRow = ((y + yy) * this.width + x) * 4;
            const srcRow = yy * w * 4;
            for (let xx = 0; xx < w; xx++) {
              this.fb[dstRow + xx * 4] = data[srcRow + xx * 4 + 2];
              this.fb[dstRow + xx * 4 + 1] = data[srcRow + xx * 4 + 1];
              this.fb[dstRow + xx * 4 + 2] = data[srcRow + xx * 4];
            }
          }
        } else if (enc === 1) {
          const c = await this.stream.read(4);
          const sx = c.readUInt16BE(0), sy = c.readUInt16BE(2);
          for (let yy = 0; yy < hh; yy++) {
            const s = ((sy + yy) * this.width + sx) * 4;
            const d = ((y + yy) * this.width + x) * 4;
            this.fb.copy(this.fb, d, s, s + w * 4);
          }
        } else if (enc === -224) {
          break; // LastRect
        } else if (enc === -223) {
          this.width = w; this.height = hh;
          this.fb = Buffer.alloc(this.width * this.height * 4);
          for (let i = 3; i < this.fb.length; i += 4) this.fb[i] = 255;
        } else if (enc === -239) {
          await this.stream.read(6 + w * hh * 4);
        } else if (enc === -308 || enc === -313) {
          await this.stream.read(4);
        } else {
          throw new Error('unsupported encoding ' + enc);
        }
      }
      return 'update';
    }
    if (type === 1) {
      const h = await this.stream.read(5);
      const count = h.readUInt16BE(3);
      await this.stream.read(count * 6);
      return 'colourmap';
    }
    if (type === 2) return 'bell';
    if (type === 3) {
      const h = await this.stream.read(7);
      const len = h.readUInt32BE(3);
      await this.stream.read(len);
      return 'cuttext';
    }
    throw new Error('unknown RFB message type ' + type);
  }
  keyEvent(down, keysym) {
    const b = Buffer.alloc(8);
    b[0] = 4; b[1] = down ? 1 : 0; b.writeUInt32BE(keysym >>> 0, 4);
    this.send(b);
  }
  pointer(mask, x, y) {
    const b = Buffer.alloc(6);
    b[0] = 5; b[1] = mask; b.writeUInt16BE(x, 2); b.writeUInt16BE(y, 4);
    this.send(b);
  }
  lumAt(x, y) {
    const i = (y * this.width + x) * 4;
    return this.fb[i] + this.fb[i + 1] + this.fb[i + 2];
  }
  boxContrast(x, y, w, h) {
    let mn = 9999, mx = -1;
    for (let yy = y; yy < y + h; yy++) for (let xx = x; xx < x + w; xx++) {
      const v = this.lumAt(xx, yy);
      if (v < mn) mn = v;
      if (v > mx) mx = v;
    }
    return mx - mn;
  }
  findCursor() {
    const w = this.width, h = this.height;
    let sum = 0, cnt = 0;
    for (let y = 20; y < h - 20; y += 17) for (let x = 20; x < w - 20; x += 17) { sum += this.lumAt(x, y); cnt++; }
    const lightMode = (sum / cnt) > 350;
    const mask = lightMode ? CURSOR_DARK : CURSOR_WHITE;
    const bw = 14, bh = 17;
    let best = null;
    for (let y = 0; y < h - bh; y++) {
      for (let x = 0; x < w - bw; x++) {
        let score = 0;
        for (const [dx, dy] of mask) {
          const v = this.lumAt(x + dx, y + dy);
          if (lightMode ? v < 250 : v > 450) score++;
        }
        const frac = score / mask.length;
        if (frac >= 0.9 && this.boxContrast(x, y, bw, bh) > 300) {
          if (!best || frac > best.frac) best = { x, y, frac, name: lightMode ? 'dark' : 'white' };
          if (frac >= 0.98) return best;
        }
      }
    }
    return best && best.frac >= 0.85 ? best : null;
  }
  async refreshFrame() {
    this.requestFull();
    const start = Date.now();
    let got = 0;
    while (Date.now() - start < 5000) {
      try {
        const kind = await this.readMessage(1500);
        if (kind === 'update') { got++; break; }
      } catch (e) { break; }
    }
    // brief settle
    await sleep(120);
  }
  async moveClick(tx, ty) {
    await this.refreshFrame();
    let c = this.findCursor();
    if (!c) { console.log('cursor not found initially'); return false; }
    const startX = c.x, startY = c.y;
    const totalDx = tx - startX, totalDy = ty - startY;
    // Choose anchor corner inside screen so cumulative relative deltas stay in bounds.
    let ax = totalDx >= 0 ? 10 : this.width - 11;
    let ay = totalDy >= 0 ? 10 : this.height - 11;
    let cumX = 0, cumY = 0;
    this.pointer(0, ax, ay);
    await sleep(35);
    const sendRel = async (dx, dy) => {
      let nx = cumX + dx, ny = cumY + dy;
      // keep pointer event coordinate within screen bounds
      const px = ax + nx, py = ay + ny;
      if (px < 0 || px >= this.width || py < 0 || py >= this.height) {
        console.log('pointer coordinate out of range, clamp step');
        dx = Math.sign(dx) * Math.min(Math.abs(dx), 50);
        dy = Math.sign(dy) * Math.min(Math.abs(dy), 50);
        nx = cumX + dx; ny = cumY + dy;
      }
      cumX = nx; cumY = ny;
      this.pointer(0, ax + cumX, ay + cumY);
      await sleep(45);
    };
    for (let iter = 0; iter < 35; iter++) {
      await this.refreshFrame();
      c = this.findCursor();
      if (!c) { console.log('cursor not found at iter', iter); return false; }
      const dx = tx - c.x, dy = ty - c.y;
      if (Math.abs(dx) <= 3 && Math.abs(dy) <= 3) {
        const px = ax + cumX, py = ay + cumY;
        this.pointer(1, px, py); await sleep(70);
        this.pointer(0, px, py); await sleep(70);
        console.log('clicked at', c.x, c.y, 'target', tx, ty, 'frac', c.frac, c.name);
        return true;
      }
      // proportional step; positive/negative small enough for acceleration feedback
      const sx = Math.max(-200, Math.min(200, Math.round(dx * 0.5)));
      const sy = Math.max(-200, Math.min(200, Math.round(dy * 0.5)));
      await sendRel(sx, sy);
    }
    console.log('moveClick did not converge', tx, ty, this.findCursor());
    return false;
  }
  async savePng(path) {
    const png = new PNG({ width: this.width, height: this.height });
    this.fb.copy(png.data, 0, 0, this.width * this.height * 4);
    writeFileSync(path, PNG.sync.write(png));
  }
  async capture(path) {
    // Request full update; collect one or more updates until frame is settled.
    this.requestFull();
    const start = Date.now();
    let got = 0;
    while (Date.now() - start < 12000) {
      const kind = await this.readMessage(8000);
      if (kind === 'update') got++;
      // After first update, wait briefly for possible follow-up rectangles.
      if (got >= 1) {
        const more = await Promise.race([
          this.readMessage(400).then((k) => k).catch(() => null),
          sleep(350).then(() => null),
        ]);
        await this.savePng(path);
        return;
      }
    }
    await this.savePng(path);
  }
  async keyCombo(combo) {
    const parts = combo.toLowerCase().split('+').map((s) => s.trim()).filter(Boolean);
    const last = parts[parts.length - 1];
    const mods = parts.slice(0, -1).map((m) => KEYMAP[m]).filter(Boolean);
    const keysym = KEYMAP[last] ?? (last.length === 1 ? last.charCodeAt(0) : null);
    if (!keysym) throw new Error('unknown key ' + combo);
    for (const m of mods) this.keyEvent(true, m);
    this.keyEvent(true, keysym);
    await sleep(30);
    this.keyEvent(false, keysym);
    for (const m of mods.reverse()) this.keyEvent(false, m);
  }
  async typeText(text, delay = 20) {
    const down = Math.max(4, Math.round(delay * 0.4));
    const up = Math.max(6, delay - down);
    for (const ch of text) {
      let base = ch, shift = false;
      const code = ch.codePointAt(0);
      if (code > 126 || code < 32) {
        if (ch === '\n') { await this.keyCombo('enter'); await sleep(up); continue; }
        if (ch === '\x03') { await this.keyCombo('ctrl+c'); await sleep(up); continue; }
        throw new Error('unsupported char U+' + code.toString(16));
      }
      if (/[A-Z]/.test(ch)) { base = ch.toLowerCase(); shift = true; }
      else if (SHIFTED[ch]) { base = SHIFTED[ch]; shift = true; }
      const keysym = base.charCodeAt(0);
      if (shift) this.keyEvent(true, KEYMAP.shift);
      this.keyEvent(true, keysym);
      await sleep(down);
      this.keyEvent(false, keysym);
      if (shift) this.keyEvent(false, KEYMAP.shift);
      await sleep(up);
    }
  }
}

async function main() {
  const [cmd, ...args] = process.argv.slice(2);
  if (!cmd) { console.error('usage: console.mjs <capture|key|type|type-secret|click|wait> ...'); process.exit(2); }
  if (cmd === 'wait') { await sleep((Number(args[0]) || 1) * 1000); return; }
  let secretText = null;
  if (cmd === 'type-secret') {
    const s = loadJson('secrets.json');
    if (!(args[0] in s)) throw new Error('secret not found: ' + args[0]);
    secretText = String(s[args[0]]);
  }
  const wsUrl = await getConsoleWsUrl();
  const ws = new WebSocket(wsUrl, ['binary']);
  await new Promise((resolve, reject) => {
    const t = setTimeout(() => reject(new Error('ws connect timeout')), 10000);
    ws.once('open', () => { clearTimeout(t); resolve(); });
    ws.once('error', (e) => { clearTimeout(t); reject(e); });
  });
  const rfb = new Rfb(ws);
  await rfb.handshake();
  if (cmd === 'capture') {
    await rfb.capture(args[0] || 'screen.png');
    console.log('captured', args[0] || 'screen.png', rfb.width + 'x' + rfb.height);
  } else if (cmd === 'key') {
    await rfb.keyCombo(args[0]);
    await sleep(250);
    console.log('key sent');
  } else if (cmd === 'type') {
    await rfb.typeText(args[0]);
    await sleep(250);
    console.log('typed ' + args[0].length + ' chars');
  } else if (cmd === 'type-file') {
    // Один сеанс на весь текст: каждый перевод строки — Enter, \x03 — Ctrl+C.
    const text = readFileSync(args[0], 'utf8');
    const delay = Number(process.env.CONSOLE_TYPE_DELAY_MS || 20);
    await sleep(Number(process.env.CONSOLE_SETTLE_MS || 1200));
    await rfb.typeText(text, delay);
    await sleep(300);
    console.log('typed file ' + args[0] + ' (' + text.length + ' chars, ' + delay + ' ms/char)');
  } else if (cmd === 'release') {
    // Снять залипшие модификаторы: отправляем только события отпускания.
    for (const name of ['shift', 'ctrl', 'alt', 'meta']) {
      rfb.keyEvent(false, KEYMAP[name]);
      await sleep(40);
    }
    console.log('modifiers released');
  } else if (cmd === 'type-secret') {
    await rfb.typeText(secretText);
    await sleep(250);
    console.log('typed secret ' + args[0] + ' (' + secretText.length + ' chars)');
  } else if (cmd === 'click') {
    const x = Number(args[0]), y = Number(args[1]);
    const btn = args[2] || 'left';
    const clicks = Number(args[3] || 1);
    const bit = btn === 'right' ? 4 : btn === 'middle' ? 2 : 1;
    // Relative VNC pointer: first event only anchors; drive cursor to top-left, then to x,y.
    rfb.pointer(0, 0, 0);
    await sleep(30);
    rfb.pointer(0, 4000, 4000);
    await sleep(30);
    rfb.pointer(0, 0, 0);
    await sleep(30);
    rfb.pointer(0, x, y);
    await sleep(50);
    for (let i = 0; i < clicks; i++) {
      rfb.pointer(bit, x, y);
      await sleep(60);
      rfb.pointer(0, x, y);
      await sleep(60);
    }
    await sleep(200);
    console.log(`clicked ${x},${y} ${btn} x${clicks}`);
  } else if (cmd === 'click-steps') {
    // Относительный указатель: сброс в левый верхний угол, затем движение малыми шагами
    // (на одном большом скачке ускорение указателя macOS завышает смещение) и клик.
    const x = Number(args[0]), y = Number(args[1]);
    const step = Number(args[2] || 4), delay = Number(args[3] || 12);
    const btn = args[4] || 'left';
    const clicks = Number(args[5] || 1);
    const bit = btn === 'right' ? 4 : btn === 'middle' ? 2 : 1;
    if (args[6] === 'rel') {
      // Относительное перемещение от текущего положения: первое событие только привязывает новое соединение.
      rfb.pointer(0, 0, 0);
      await sleep(120);
    } else {
      rfb.pointer(0, 4000, 4000);
      await sleep(80);
      rfb.pointer(0, 0, 0);
      await sleep(150);
    }
    let cx = 0, cy = 0;
    while (cx < x || cy < y) {
      cx = Math.min(x, cx + step);
      cy = Math.min(y, cy + step);
      rfb.pointer(0, cx, cy);
      await sleep(delay);
    }
    await sleep(200);
    for (let i = 0; i < clicks; i++) {
      rfb.pointer(bit, x, y);
      await sleep(70);
      rfb.pointer(0, x, y);
      await sleep(70);
    }
    await sleep(200);
    console.log(`clicked ${x},${y} ${btn} x${clicks} in steps of ${step}` + (args[6] === 'rel' ? ' (relative)' : ''));
  } else if (cmd === 'scroll') {
    // Прокрутка колесом мыши в точке (x, y): сброс в левый верхний угол, движение малыми шагами,
    // затем нажатия колеса (маска 16 — вниз, 8 — вверх).
    const x = Number(args[0]), y = Number(args[1]);
    const notches = Number(args[2] || 3);
    const dir = args[3] === 'up' ? 8 : 16;
    const step = 4, delay = 12;
    rfb.pointer(0, 4000, 4000);
    await sleep(80);
    rfb.pointer(0, 0, 0);
    await sleep(150);
    let cx = 0, cy = 0;
    while (cx < x || cy < y) {
      cx = Math.min(x, cx + step);
      cy = Math.min(y, cy + step);
      rfb.pointer(0, cx, cy);
      await sleep(delay);
    }
    await sleep(150);
    for (let i = 0; i < notches; i++) {
      rfb.pointer(dir, x, y);
      await sleep(40);
      rfb.pointer(0, x, y);
      await sleep(60);
    }
    await sleep(300);
    console.log(`scrolled ${notches} ${args[3] === 'up' ? 'up' : 'down'} at ${x},${y}`);
  } else if (cmd === 'press') {
    rfb.pointer(0, 640, 400);
    await sleep(30);
    rfb.pointer(1, 640, 400);
    await sleep(70);
    rfb.pointer(0, 640, 400);
    await sleep(70);
    console.log('pressed at current cursor');
  } else if (cmd === 'cursor') {
    await rfb.refreshFrame();
    console.log('cursor', JSON.stringify(rfb.findCursor()));
  } else if (cmd === 'clickat') {
    const x = Number(args[0]), y = Number(args[1]);
    const ok = await rfb.moveClick(x, y);
    console.log('clickat', ok ? 'ok' : 'fail');
    if (args[2]) { await rfb.keyCombo(args[2]); await sleep(200); console.log('sent key', args[2]); }
  } else if (cmd === 'rel') {
    const dx = Number(args[0]), dy = Number(args[1]);
    // New RFB connection: first pointer event only anchors; second produces a relative move.
    rfb.pointer(0, 30000, 30000);
    await sleep(30);
    rfb.pointer(0, 30000 + dx, 30000 + dy);
    await sleep(50);
    console.log('moved rel', dx, dy);
  } else if (cmd === 'burst') {
    const dir = args[0];
    const count = Number(args[1] || 20);
    const interval = Number(args[2] || 300);
    const { mkdirSync } = await import('node:fs');
    mkdirSync(dir, { recursive: true });
    for (let i = 0; i < count; i++) {
      rfb.requestFull();
      const start = Date.now();
      while (Date.now() - start < 5000) {
        const kind = await rfb.readMessage(4000).catch(() => null);
        if (!kind) break;
        if (kind === 'update') break;
      }
      const name = `${dir}/f_${String(i).padStart(4, '0')}.png`;
      await rfb.savePng(name);
      await sleep(interval);
    }
    console.log('burst done', count);
  } else if (cmd === 'record') {
    const dir = args[0];
    const seconds = Number(args[1] || 10);
    const { mkdirSync } = await import('node:fs');
    const { createHash } = await import('node:crypto');
    mkdirSync(dir, { recursive: true });
    const t0 = Date.now();
    let idx = 0, lastHash = '';
    const reqInc = () => {
      const b = Buffer.alloc(10);
      b[0] = 3; b[1] = 1;
      b.writeUInt16BE(0, 2); b.writeUInt16BE(0, 4);
      b.writeUInt16BE(rfb.width, 6); b.writeUInt16BE(rfb.height, 8);
      rfb.send(b);
    };
    while (Date.now() - t0 < seconds * 1000) {
      reqInc();
      let kind;
      try { kind = await rfb.readMessage(2000); } catch { continue; }
      if (kind === 'update') {
        const h = createHash('md5').update(rfb.fb).digest('hex');
        if (h !== lastHash) {
          lastHash = h;
          await rfb.savePng(`${dir}/r_${String(idx++).padStart(4, '0')}.png`);
        }
      }
    }
    console.log('record done frames', idx);
  } else {
    throw new Error('unknown command ' + cmd);
  }
  await sleep(100);
  ws.close();
  await sleep(100);
}

main().catch((e) => { console.error('console error:', e.message); process.exit(1); });
