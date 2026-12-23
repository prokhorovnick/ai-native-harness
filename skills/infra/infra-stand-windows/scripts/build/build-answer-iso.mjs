import { ISOWriter, ISOReader } from '@gcu/iso9660';
import fs from 'node:fs';
import path from 'node:path';

const src = process.argv[2];
const out = process.argv[3];
if (!src || !out) { console.error('usage: build-answer-iso.mjs <dir> <out.iso>'); process.exit(2); }

const w = new ISOWriter({ volumeId: 'ANSWER', joliet: true });
function addFile(rel) {
  const full = path.join(src, rel);
  w.add('/' + rel.split(path.sep).join('/'), new Uint8Array(fs.readFileSync(full)));
  console.log('add', rel, fs.statSync(full).size);
}
addFile('autounattend.xml');
for (const name of fs.readdirSync(path.join(src, 'oem'))) {
  addFile(path.join('oem', name));
}
const data = w.toUint8Array();
fs.writeFileSync(out, data);
console.log('iso written', out, data.length, 'bytes');

// verify by reading back
const r = new ISOReader(data.buffer.slice(data.byteOffset, data.byteOffset + data.byteLength));
for (const e of r.list()) console.log('  entry:', e.path, e.size, e.isDirectory ? 'dir' : 'file');
