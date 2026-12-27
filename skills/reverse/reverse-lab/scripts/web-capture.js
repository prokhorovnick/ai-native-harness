// Вход в комнату через веб-клиент в браузере с перехватом сообщений.
// Запуск: PLAYWRIGHT_CORE=<путь к playwright-core> node web-capture.js <ссылка> <имя> <файл.jsonl> [снимок.png] [--raw]
// По умолчанию сохраняются вид, порядок и разрешённые поля сообщений без учётных данных,
// адресов и текста SDP. Полные кадры — только с --raw и только в закрытое хранилище.
const fs = require('fs');

const SDP_LINES = /^(m=|a=mid:|a=sendonly|a=recvonly|a=sendrecv|a=inactive|a=setup:|a=group:)/;
const sdpShape = (sdp) => String(sdp || '').split(/\r?\n/).filter((line) => SDP_LINES.test(line));
const ids = (value) => (Array.isArray(value) ? value.map((item) => item && item.id) : []);
const offerView = (v) => ({ pcSeq: v.pcSeq, tracks: (v.tracks || []).map((t) => ({ kind: t.kind, mid: t.mid, priority: t.priority })), sdp: sdpShape(v.sdp) });
const answerView = (v) => ({ pcSeq: v.pcSeq, sdp: sdpShape(v.sdp) });

const ALLOWED = {
  hello: (v) => ({ keys: Object.keys(v), sendAudio: v.sendAudio, sendVideo: v.sendVideo, sendSharing: v.sendSharing, capabilitiesOffer: Object.keys(v.capabilitiesOffer || {}) }),
  serverHello: (v) => ({
    keys: Object.keys(v),
    capabilitiesAnswer: v.capabilitiesAnswer,
    iceHosts: ((v.rtcConfiguration || {}).iceServers || []).map((server) => [].concat(server.urls || []).map((url) => String(url).replace(/^\w+:/, '').split(/[:?]/)[0])),
  }),
  setSlots: (v) => v,
  setSlotsOffset: (v) => v,
  ack: (v) => v,
  webrtcIceCandidate: (v) => {
    const parts = String(v.candidate || '').split(' ');
    return { target: v.target, pcSeq: v.pcSeq, sdpMid: v.sdpMid, sdpMlineIndex: v.sdpMlineIndex, type: parts[parts.indexOf('typ') + 1] || null };
  },
  publisherSdpOffer: offerView,
  subscriberSdpOffer: offerView,
  publisherSdpAnswer: answerView,
  subscriberSdpAnswer: answerView,
  slotsConfig: (v) => ({ key: v.key, offset: v.offset, slots: (v.slots || []).length }),
  upsertDescription: (v) => ({ count: (v.description || []).length, ids: ids(v.description) }),
  updateDescription: (v) => ({ count: (v.description || []).length, ids: ids(v.description) }),
  removeDescription: (v) => ({ keys: Object.keys(v) }),
  notification: (v) => ({ keys: Object.keys(v), notificationId: v.notificationId }),
  ping: () => ({}),
  pong: () => ({}),
};

// Обезличенная запись кадра: направление, хост, вид сообщения и разрешённые поля.
function redact(dir, url, payload) {
  const host = String(url).replace(/^wss?:\/\//, '').split('/')[0];
  let parsed = null;
  try { parsed = JSON.parse(payload); } catch (error) { parsed = null; }
  if (!parsed || typeof parsed !== 'object') return { dir, host, kind: 'не JSON', size: String(payload).length };
  const kind = Object.keys(parsed).filter((key) => key !== 'uid')[0] || 'без вида';
  const body = parsed[kind];
  const view = ALLOWED[kind] ? ALLOWED[kind](body || {}) : { keys: Object.keys(body || {}) };
  return { dir, host, kind, hasUid: typeof parsed.uid === 'string', view };
}

async function main() {
  const { chromium } = require(process.env.PLAYWRIGHT_CORE);
  const [room, name, outFile, shot] = process.argv.slice(2).filter((arg) => arg !== '--raw');
  const raw = process.argv.includes('--raw');
  const browser = await chromium.launch({
    headless: true,
    args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', '--autoplay-policy=no-user-gesture-required'],
  });
  const context = await browser.newContext({ permissions: ['camera', 'microphone'], locale: 'ru-RU' });
  const page = await context.newPage();
  const out = fs.createWriteStream(outFile);
  let frames = 0;
  page.on('websocket', (ws) => {
    const url = ws.url();
    const record = (dir) => (frame) => {
      frames += 1;
      out.write(JSON.stringify(raw ? { dir, url, data: frame.payload } : redact(dir, url, frame.payload)) + '\n');
    };
    ws.on('framesent', record('sent'));
    ws.on('framereceived', record('recv'));
  });
  await page.goto(room, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.waitForTimeout(7000);
  let filled = false;
  for (const frame of page.frames()) {
    const input = frame.locator('input[type="text"], input:not([type])').first();
    if (!filled && await input.count()) {
      await input.fill(name, { timeout: 5000 }).catch(() => {});
      filled = true;
    }
    const button = frame.getByRole('button', { name: 'Подключиться', exact: false }).first();
    if (await button.count()) {
      await button.click({ timeout: 8000 }).catch(() => {});
      break;
    }
  }
  await page.waitForTimeout(25000);
  if (shot) await page.screenshot({ path: shot });
  await new Promise((resolve) => out.end(resolve));
  console.log(JSON.stringify({ filled, frames, raw }));
  await browser.close();
}

module.exports = { redact };
if (require.main === module) {
  main().catch((error) => { console.error('ERR', error.message.split('\n')[0]); process.exit(1); });
}
