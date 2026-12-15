import puppeteer from 'puppeteer';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.dirname(fileURLToPath(import.meta.url));
const timings = JSON.parse(fs.readFileSync(path.join(root, 'data', 'timings.json'), 'utf8'));
const framesDir = path.join(root, 'frames');
fs.rmSync(framesDir, { recursive: true, force: true });
fs.mkdirSync(framesDir, { recursive: true });
const FPS = 30;
const total = Math.ceil(timings.duration * FPS);
const browser = await puppeteer.launch({
  headless: 'new',
  args: ['--no-sandbox', '--disable-dev-shm-usage', '--font-render-hinting=none'],
});
const page = await browser.newPage();
await page.setViewport({ width: 1080, height: 1920, deviceScaleFactor: 1 });
await page.goto('file://' + path.join(root, 'index.html'), { waitUntil: 'load' });
await page.evaluate(d => window.setData(d), timings);
for (let i = 0; i < total; i++) {
  await page.evaluate(t => window.draw(t), i / FPS);
  await page.screenshot({ path: path.join(framesDir, `f${String(i).padStart(5, '0')}.png`) });
  if (i % 150 === 0) console.log(`frame ${i}/${total}`);
}
await browser.close();
console.log(`rendered ${total} frames, duration ${timings.duration.toFixed(2)}s`);
