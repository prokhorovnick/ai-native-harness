#!/usr/bin/env node
// RFB-клиент для Screen Sharing macOS: TCP и аутентификация Apple Remote Desktop (тип 30).
// Использование: node vnc.mjs <host> <port> <команда> [аргументы]
//   capture <out.png> | key <комбо> | type <текст> | type-env <ПЕРЕМЕННАЯ> | type-secret | click <x> <y> [left|right] [кликов]
// Учётные данные: MACOS_VNC_USER (по умолчанию tester) и MACOS_VNC_PASSWORD; если переменной нет,
// пароль пользователя стенда берётся из профиля `~/.config/zephyr/manage-macos/secrets.json`
// (каталог переопределяется MANAGE_MACOS_CONFIG_DIR). Значения не печатаются.
// Особенности: клавиша Command до гостя не доходит; для заглавных букв и знаков отправляется keysym
// самого символа (сервер сам добавляет Shift).
import net from 'node:net';
import { createHash, createCipheriv, randomBytes } from 'node:crypto';
import { readFileSync, writeFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { join } from 'node:path';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { PNG } = require('pngjs');

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

class ByteStream {
  constructor() { this.buf = Buffer.alloc(0); this.waiter = null; this.closed = false; }
  push(chunk) {
    this.buf = this.buf.length ? Buffer.concat([this.buf, chunk]) : chunk;
    if (this.waiter) { const w = this.waiter; this.waiter = null; w(); }
  }
  close() { this.closed = true; if (this.waiter) { const w = this.waiter; this.waiter = null; w(); } }
  async read(n, timeoutMs = 20000) {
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

function modPow(base, exp, mod) {
  let result = 1n;
  let b = base % mod;
  let e = exp;
  while (e > 0n) {
    if (e & 1n) result = (result * b) % mod;
    b = (b * b) % mod;
    e >>= 1n;
  }
  return result;
}

class Rfb {
  constructor(sock) {
    this.sock = sock;
    this.stream = new ByteStream();
    this.width = 0; this.height = 0; this.fb = null;
    sock.on('data', (data) => this.stream.push(data));
    sock.on('close', () => this.stream.close());
    sock.on('error', (e) => { this.sockError = e; this.stream.close(); });
  }
  send(buf) { this.sock.write(buf); }
  async handshake(user, password) {
    const banner = (await this.stream.read(12)).toString('latin1');
    if (!banner.startsWith('RFB ')) throw new Error('bad RFB banner');
    this.send(Buffer.from('RFB 003.008\n', 'latin1'));
    const nTypes = (await this.stream.read(1))[0];
    if (nTypes === 0) {
      const len = (await this.stream.read(4)).readUInt32BE(0);
      throw new Error('RFB refused: ' + (await this.stream.read(len)).toString('utf8'));
    }
    const types = await this.stream.read(nTypes);
    if (!types.includes(30)) throw new Error('сервер не предлагает ARD (30), типы: ' + [...types].join(','));
    this.send(Buffer.from([30]));
    // Формат Apple Remote Desktop: U16 генератор, U16 длина простого числа, простое число, открытый ключ сервера.
    const genBuf = await this.stream.read(2);
    const G = BigInt('0x' + genBuf.toString('hex'));
    const primeLen = (await this.stream.read(2)).readUInt16BE(0);
    const p = await this.stream.read(primeLen);
    const peer = await this.stream.read(primeLen);
    const P = BigInt('0x' + p.toString('hex'));
    const Ks = BigInt('0x' + peer.toString('hex'));
    let y = 0n;
    do { y = BigInt('0x' + randomBytes(primeLen).toString('hex')); } while (y <= 1n || y >= P);
    const Kc = modPow(G, y, P);
    const K = modPow(Ks, y, P);
    const kcBuf = Buffer.from(Kc.toString(16).padStart(primeLen * 2, '0'), 'hex');
    const kBuf = Buffer.from(K.toString(16).padStart(primeLen * 2, '0'), 'hex');
    const aesKey = createHash('md5').update(kBuf).digest();
    // Поля имени и пароля — по 64 байта: значение, нулевой байт, случайное заполнение.
    const credential = (text) => {
      const data = Buffer.from(text + '\0', 'utf8');
      if (data.length > 64) throw new Error('учётные данные длиннее 63 байт');
      return Buffer.concat([data, randomBytes(64 - data.length)]);
    };
    const cipher = createCipheriv('aes-128-ecb', aesKey, null);
    cipher.setAutoPadding(false);
    const ciphertext = Buffer.concat([cipher.update(Buffer.concat([credential(user), credential(password)])), cipher.final()]);
    // Порядок: зашифрованные учётные данные, затем открытый ключ клиента.
    this.send(Buffer.concat([ciphertext, kcBuf]));
    const result = (await this.stream.read(4)).readUInt32BE(0);
    if (result !== 0) throw new Error('ARD: отказ аутентификации, код ' + result);
    this.send(Buffer.from([1])); // ClientInit shared
    const head = await this.stream.read(4);
    this.width = head.readUInt16BE(0);
    this.height = head.readUInt16BE(2);
    await this.stream.read(16);
    const nameLen = (await this.stream.read(4)).readUInt32BE(0);
    await this.stream.read(nameLen);
    const pf = Buffer.from([0, 0, 0, 0, 32, 24, 0, 1, 0, 255, 0, 255, 0, 255, 16, 8, 0, 0, 0, 0]);
    this.send(pf);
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
  async readMessage(timeoutMs = 20000) {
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
          break;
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
      for (let i = 0; i < count; i++) {
        const len = (await this.stream.read(4)).readUInt32BE(0);
        await this.stream.read(len);
      }
      return 'cuttext';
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
      const code = ch.codePointAt(0);
      if (code > 126 || code < 32) {
        if (ch === '\n') { await this.keyCombo('enter'); await sleep(up); continue; }
        throw new Error('unsupported char U+' + code.toString(16));
      }
      // RFB: отправляем keysym самого символа — сервер Screen Sharing сам добавляет Shift
      // для заглавных букв и знаков; явное нажатие Shift он игнорирует.
      this.keyEvent(true, code);
      await sleep(down);
      this.keyEvent(false, code);
      await sleep(up);
    }
  }
  async capture(out) {
    this.requestFull();
    const start = Date.now();
    let got = 0;
    while (Date.now() - start < 15000) {
      const kind = await this.readMessage(10000);
      if (kind === 'update') got++;
      if (got >= 1) {
        const more = await Promise.race([this.readMessage(700).then(() => true).catch(() => false), sleep(700).then(() => false)]);
        if (!more) break;
      }
    }
    const png = new PNG({ width: this.width, height: this.height });
    this.fb.copy(png.data);
    writeFileSync(out, PNG.sync.write(png));
    console.log('captured', out, this.width + 'x' + this.height);
  }
}

async function main() {
  const [host, port, cmd, ...args] = process.argv.slice(2);
  if (!host || !port || !cmd) throw new Error('использование: vnc.mjs <host> <port> <capture|key|type|type-env|type-secret|click> [аргументы]');
  const user = process.env.MACOS_VNC_USER || 'tester';
  let password = process.env.MACOS_VNC_PASSWORD;
  if (!password) {
    // Пароль пользователя стенда берётся из локального профиля (значение не печатается).
    const dir = process.env.MANAGE_MACOS_CONFIG_DIR || join(homedir(), '.config', 'zephyr', 'manage-macos');
    try { password = JSON.parse(readFileSync(join(dir, 'secrets.json'), 'utf8')).tester_password; } catch { /* нет профиля */ }
  }
  if (!password) throw new Error('нет MACOS_VNC_PASSWORD в окружении и профиля стенда');
  const sock = net.connect(Number(port), host);
  await new Promise((resolve, reject) => {
    const t = setTimeout(() => reject(new Error('tcp connect timeout')), 15000);
    sock.once('connect', () => { clearTimeout(t); resolve(); });
    sock.once('error', (e) => { clearTimeout(t); reject(e); });
  });
  const rfb = new Rfb(sock);
  await rfb.handshake(user, password);
  if (cmd === 'capture') {
    await rfb.capture(args[0] || 'screen.png');
  } else if (cmd === 'key') {
    await rfb.keyCombo(args[0]);
    await sleep(250);
    console.log('key sent');
  } else if (cmd === 'type') {
    await rfb.typeText(args[0], Number(process.env.MACOS_VNC_DELAY_MS || 20));
    await sleep(250);
    console.log('typed ' + args[0].length + ' chars');
  } else if (cmd === 'type-env') {
    const value = process.env[args[0]];
    if (!value) throw new Error('нет переменной окружения ' + args[0]);
    await rfb.typeText(value);
    await sleep(250);
    console.log('typed env ' + args[0] + ' (' + value.length + ' chars)');
  } else if (cmd === 'type-secret') {
    await rfb.typeText(password);
    await sleep(250);
    console.log('typed secret (' + password.length + ' chars)');
  } else if (cmd === 'click') {
    const x = Number(args[0]), y = Number(args[1]);
    const btn = args[2] || 'left';
    const clicks = Number(args[3] || 1);
    const bit = btn === 'right' ? 4 : btn === 'middle' ? 2 : 1;
    rfb.pointer(0, x, y);
    await sleep(60);
    for (let i = 0; i < clicks; i++) {
      rfb.pointer(bit, x, y);
      await sleep(60);
      rfb.pointer(0, x, y);
      await sleep(60);
    }
    console.log(`clicked ${x},${y} ${btn} x${clicks}`);
  } else {
    throw new Error('unknown command ' + cmd);
  }
  sock.end();
}

main().catch((e) => { console.error('vnc: ' + e.message); process.exit(1); });
