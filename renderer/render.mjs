// Med Pro frame renderer (GitHub Actions only — do not render locally).
// Usage:
//   node render.mjs --script <script.json> [--style inside-out]
//                   [--timings <data/timings.json>] [--frames <dir>] [--fps 30]
// Timings/frames default to <scriptdir>/data/timings.json and <scriptdir>/frames.
import puppeteer from 'puppeteer';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const STYLES = ['inside-out', 'deep-dive', 'stick-story', 'tall-tale',
  'night-file', 'paper-atlas', 'presenter', 'drama'];

function arg(name, fallback) {
  const i = process.argv.indexOf('--' + name);
  return i >= 0 && process.argv[i + 1] ? process.argv[i + 1] : fallback;
}

const root = path.dirname(fileURLToPath(import.meta.url));
const scriptPath = arg('script');
if (!scriptPath) {
  console.error('usage: node render.mjs --script <script.json> [--style <style>] ' +
    '[--timings <timings.json>] [--frames <dir>] [--fps 30]');
  process.exit(1);
}
const scriptAbs = path.resolve(scriptPath);
const scriptDir = path.dirname(scriptAbs);
const script = JSON.parse(fs.readFileSync(scriptAbs, 'utf8'));
const style = arg('style', script.style || 'inside-out');
if (!STYLES.includes(style)) {
  console.error(`unknown style "${style}"; use one of: ${STYLES.join(', ')}`);
  process.exit(1);
}
const timingsPath = path.resolve(arg('timings', path.join(scriptDir, 'data', 'timings.json')));
const timings = JSON.parse(fs.readFileSync(timingsPath, 'utf8'));
const FPS = parseInt(arg('fps', (style === 'deep-dive' || style === 'night-file') ? '24' : '30'), 10);
const framesDir = path.resolve(arg('frames', path.join(scriptDir, 'frames')));

// Merge: timings carry word timings; script carries title/visuals/terms.
const data = {
  ...timings,
  style,
  title: script.title || timings.title || '',
  series: script.series || timings.series || 'أفكار طبية غريبة',
  scenes: timings.scenes.map((s, i) => ({
    ...s,
    visual: (script.scenes[i] && script.scenes[i].visual) || s.visual || {},
    emotion: (script.scenes[i] && script.scenes[i].emotion) || s.emotion || 'neutral',
    // renderer talking-flags key off doctor/patient; map script role to that
    speaker: (() => { const r = (script.scenes[i] && script.scenes[i].role) || s.role || '';
      if (r === 'doctor') return 'doctor';
      if (r.startsWith('patient')) return 'patient';
      return (script.scenes[i] && script.scenes[i].speaker) || s.speaker || ''; })(),
    termAr: s.termAr || (script.scenes[i] || {}).termAr || '',
    termEn: s.termEn || (script.scenes[i] || {}).termEn || '',
  })),
};

fs.rmSync(framesDir, { recursive: true, force: true });
fs.mkdirSync(framesDir, { recursive: true });
const total = Math.ceil(data.duration * FPS);
console.log(`style=${style} fps=${FPS} duration=${data.duration}s frames=${total}`);

const browser = await puppeteer.launch({
  headless: 'new',
  args: ['--no-sandbox', '--disable-dev-shm-usage', '--font-render-hinting=none'],
});
const page = await browser.newPage();
await page.setViewport({ width: 1080, height: 1920, deviceScaleFactor: 1 });
page.on('pageerror', e => { console.error('page error:', e.message); process.exitCode = 1; });
await page.goto('file://' + path.join(root, 'index.html'), { waitUntil: 'load' });
await page.evaluate(d => window.setData(d), data);
for (let i = 0; i < total; i++) {
  await page.evaluate(t => window.draw(t), i / FPS);
  await page.screenshot({ path: path.join(framesDir, `f${String(i).padStart(5, '0')}.png`) });
  if (i % 150 === 0) console.log(`frame ${i}/${total}`);
}
await browser.close();
console.log(`rendered ${total} frames at ${FPS}fps -> ${framesDir}`);
