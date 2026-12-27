// Вход в комнату через веб-клиент в браузере с перехватом кадров WebSocket.
// Запуск: PLAYWRIGHT_CORE=<путь к playwright-core> node web-capture.js <ссылка> <имя> <файл.jsonl> [снимок.png]
const { chromium } = require(process.env.PLAYWRIGHT_CORE);
const fs = require('fs');
const [room, name, outFile, shot] = process.argv.slice(2);
(async () => {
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
    const record = (dir) => (frame) => { frames += 1; out.write(JSON.stringify({ dir, url, data: frame.payload }) + '\n'); };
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
  console.log(JSON.stringify({ filled, frames }));
  await browser.close();
})().catch((error) => { console.error('ERR', error.message.split('\n')[0]); process.exit(1); });
