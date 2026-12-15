'use strict';
/* Med Pro renderer — 8 styles, one canvas 1080x1920.
   window.setData({style,title,series,duration,scenes:[{start,end,display,
     termAr,termEn,emotion,speaker,visual,words:[{text,start,end}]}]})
   window.draw(t) — pure function of time, no state between frames.
   Styles: inside-out | deep-dive | stick-story | tall-tale |
           night-file | paper-atlas | presenter | drama
   Identity everywhere: maroon #6E1423 / gold #C9A227 / ivory #F7F1E5,
   RTL word-highlight captions, Arabic+English term card, progress, end card. */
const cv = document.getElementById('c'), ctx = cv.getContext('2d');
const W = 1080, H = 1920;
const C = {
  bg: '#F7F1E5', maroon: '#6E1423', maroon2: '#8C1D2F', gold: '#C9A227',
  gold2: '#FFD43B', ink: '#1A1A1E', cyan: '#4FD1E8', red: '#D62839',
  pink: '#E57A8A', skin: '#E8B89A', skin2: '#C98A5E', bone: '#FFF8EA',
  teal: '#0E7C7B', green: '#2E9E5B', navy: '#14213D', parchment: '#EFE3C8',
  paper: '#FBF6E9', dark: '#0D0D12', cream: '#F3EAD3', sky: '#AEE3F5',
};
let DATA = null;
window.setData = d => { DATA = d; };

const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const seg = (t, a, b) => clamp((t - a) / Math.max(b - a, 0.001), 0, 1);
const lerp = (a, b, t) => a + (b - a) * t;
const eo = t => 1 - Math.pow(1 - t, 3);
const eio = t => t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
const eob = t => { const c = 1.70158; return 1 + (c + 1) * Math.pow(t - 1, 3) + c * Math.pow(t - 1, 2); };
const rnd = seed => { const x = Math.sin(seed * 127.1 + 311.7) * 43758.5453; return x - Math.floor(x); };

function rr(x, y, w, h, r) { ctx.beginPath(); ctx.roundRect(x, y, w, h, r); }
function circ(x, y, r, fill) { ctx.fillStyle = fill; ctx.beginPath(); ctx.arc(x, y, r, 0, 7); ctx.fill(); }
function ell(x, y, rx, ry, fill, rot) {
  ctx.fillStyle = fill; ctx.beginPath(); ctx.ellipse(x, y, rx, ry, rot || 0, 0, 7); ctx.fill();
}
function line(x1, y1, x2, y2, stroke, w) {
  ctx.strokeStyle = stroke; ctx.lineWidth = w; ctx.lineCap = 'round';
  ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke();
}
function text(s, x, y, size, fill, align, weight) {
  ctx.fillStyle = fill;
  ctx.font = `${weight || 800} ${size}px "Noto Sans Arabic","Noto Kufi Arabic",Arial,sans-serif`;
  ctx.textAlign = align || 'center'; ctx.textBaseline = 'middle';
  ctx.direction = 'rtl'; ctx.fillText(s, x, y);
}
function latin(s, x, y, size, fill, align, weight) {
  ctx.fillStyle = fill;
  ctx.font = `${weight || 700} ${size}px Arial,sans-serif`;
  ctx.textAlign = align || 'center'; ctx.textBaseline = 'middle';
  ctx.direction = 'ltr'; ctx.fillText(s, x, y);
}
function wrapWords(s, maxW, size, weight) {
  ctx.font = `${weight || 800} ${size}px "Noto Sans Arabic",Arial,sans-serif`;
  const words = String(s || '').split(/\s+/).filter(Boolean); // punctuation stays attached: token count == spoken word count
  const lines = []; let cur = [];
  words.forEach((w, i) => {
    const test = [...cur, [w, i]].map(x => x[0]).join(' ');
    if (ctx.measureText(test).width > maxW && cur.length) { lines.push(cur); cur = [[w, i]]; }
    else cur.push([w, i]);
  });
  if (cur.length) lines.push(cur);
  return { words, lines };
}

/* ---------- shared chrome: header, term card, captions, progress, end ---------- */
function header(dark) { /* no internal labels in frame (owner rule) */ }
function termCard(scene, p) {
  if (!scene || !scene.termAr) return;
  const a = Math.max(eob(seg(p, 0, 0.16)), 0.001);
  ctx.save(); ctx.translate(540, 292); ctx.scale(a, a);
  ctx.fillStyle = 'rgba(0,0,0,0.18)'; rr(-424, -50, 860, 116, 34); ctx.fill();
  ctx.fillStyle = '#fff'; rr(-430, -58, 860, 116, 34); ctx.fill();
  ctx.strokeStyle = C.gold; ctx.lineWidth = 5; rr(-430, -58, 860, 116, 34); ctx.stroke();
  const arSize = scene.termAr.length > 26 ? 42 : 50;
  text(scene.termAr, scene.termEn ? 205 : 0, 0, arSize, C.maroon);
  if (scene.termEn) {
    const enSize = scene.termEn.length > 30 ? 27 : 34;
    latin(scene.termEn, -238, 2, enSize, C.teal, 'center', 700);
  }
  ctx.restore();
}
function activeWord(scene, t, wordCount) {
  const timed = scene.words || [];
  if (!timed.length || !wordCount) return -1;
  if (t < timed[0].start || t >= scene.end) return -1; // lead-in / gap / outro: no highlight
  let idx = -1, phase = 0;
  for (let i = 0; i < timed.length; i++) {
    const w = timed[i];
    if (t >= w.start && t < w.end) { idx = i; phase = (t - w.start) / Math.max(w.end - w.start, 0.01); break; }
    if (t >= w.end) { idx = i; phase = 1; } // between words: hold last spoken word
  }
  if (idx < 0) return -1;
  if (wordCount === timed.length) return idx; // exact: highlighted == spoken
  // counts differ (extra/missing tokens): time-proportion across display words
  return clamp(Math.floor(((idx + phase) / timed.length) * wordCount), 0, wordCount - 1);
}
/* Mouth aperture 0..1 driven ONLY by word timings: open inside a word
   interval (envelope x ~9Hz syllable oscillation), closed between
   words/scenes and during lead/gaps/outro. No free-running flap. */
function mouthAperture(scene, t) {
  const timed = (scene && scene.words) || [];
  for (let i = 0; i < timed.length; i++) {
    const w = timed[i];
    if (t >= w.start && t < w.end) {
      const phase = (t - w.start) / Math.max(w.end - w.start, 0.01);
      const envelope = Math.pow(Math.sin(Math.PI * clamp(phase, 0, 1)), 0.65);
      const syllable = 0.5 + 0.5 * Math.sin(2 * Math.PI * 9 * (t - w.start) - Math.PI / 2 + i * 0.9);
      return clamp(envelope * (0.38 + 0.62 * syllable), 0, 1);
    }
  }
  return 0;
}
function speakingWho(scene) {
  const r = String((scene && scene.role) || ''), sp = String((scene && scene.speaker) || '');
  if (r === 'doctor' || sp === 'doctor' || sp.includes('ميدبرو')) return 'doctor';
  if (r.startsWith('patient') || sp === 'patient') return 'patient';
  if (r === 'playful' || sp.includes('زقزوق')) return 'playful';
  return 'narrator'; // narrator-*, second-*, راوية, صوت سائل, unknown
}
/* Aperture for a character: only the speaking character's mouth moves.
   who = array of identities this on-screen character can voice. */
function mouthFor(scene, t, who) {
  return who.includes(speakingWho(scene)) ? mouthAperture(scene, t) : 0;
}
/* RTL captions: gold highlight rides the spoken word. big=true => Drama size. */
function captions(scene, t, opts) {
  if (!scene) return;
  const o = opts || {};
  const size = o.big ? 74 : 58, lineH = o.big ? 128 : 104;
  const { words, lines } = wrapWords(scene.display, o.big ? 880 : 860, size);
  const active = activeWord(scene, t, words.length);
  const maxLines = o.big ? 2 : 3;
  // Drama: keep the active line on screen instead of always the first lines.
  let startLine = 0;
  if (o.big && lines.length > maxLines) {
    const li = lines.findIndex(ln => ln.some(([, i]) => i === active));
    startLine = clamp(li < 0 ? 0 : li, 0, lines.length - maxLines);
  }
  const shown = lines.slice(startLine, startLine + maxLines);
  const boxH = o.big ? 300 : 330, boxY = 1435 + (330 - boxH);
  ctx.fillStyle = o.bar || 'rgba(110,20,35,0.96)'; rr(55, boxY, 970, boxH, 42); ctx.fill();
  ctx.strokeStyle = C.gold; ctx.lineWidth = 5; rr(55, boxY, 970, boxH, 42); ctx.stroke();
  ctx.font = `800 ${size}px "Noto Sans Arabic",Arial,sans-serif`;
  const y0 = boxY + boxH / 2 - (shown.length - 1) * lineH / 2;
  shown.forEach((ln, li) => {
    const widths = ln.map(([w]) => ctx.measureText(w).width);
    const total = widths.reduce((a, b) => a + b, 0) + (ln.length - 1) * 22;
    let x = 540 + total / 2; const y = y0 + li * lineH;
    ln.forEach(([w, i], k) => {
      const wd = widths[k]; x -= wd / 2;
      const isActive = i === active;
      if (isActive) { ctx.fillStyle = C.gold; rr(x - wd / 2 - 14, y - size * 0.82, wd + 28, size * 1.64, 24); ctx.fill(); }
      text(w, x, y, isActive ? size + 6 : size,
        isActive ? C.maroon : (i < active ? '#fff' : 'rgba(255,255,255,0.62)'));
      x -= wd / 2 + 22;
    });
  });
}
function progress(t, dur, dark) {
  ctx.fillStyle = dark ? 'rgba(255,255,255,0.22)' : 'rgba(26,26,30,0.18)';
  rr(70, 1845, 940, 16, 8); ctx.fill();
  ctx.fillStyle = C.gold; rr(70, 1845, 940 * clamp(t / dur, 0, 1), 16, 8); ctx.fill();
}
function endCard(t, dur) { /* no branding end card */ }
function redX(x, y, s, alpha) {
  ctx.save(); ctx.globalAlpha = alpha == null ? 1 : alpha;
  line(x - 55 * s, y - 55 * s, x + 55 * s, y + 55 * s, C.red, 30 * s);
  line(x + 55 * s, y - 55 * s, x - 55 * s, y + 55 * s, C.red, 30 * s);
  ctx.restore();
}
function checkMark(x, y, s, color) {
  ctx.strokeStyle = color || '#fff'; ctx.lineWidth = 16 * s; ctx.lineCap = 'round';
  ctx.lineJoin = 'round'; ctx.beginPath();
  ctx.moveTo(x - 34 * s, y + 2 * s); ctx.lineTo(x - 8 * s, y + 30 * s);
  ctx.lineTo(x + 40 * s, y - 34 * s); ctx.stroke();
}
function warningSign(x, y, s, p) {
  const a = eob(seg(p, 0.1, 0.4));
  ctx.save(); ctx.translate(x, y); ctx.scale(Math.max(a, 0.001), Math.max(a, 0.001));
  ctx.fillStyle = C.gold2; ctx.strokeStyle = C.ink; ctx.lineWidth = 9;
  ctx.beginPath(); ctx.moveTo(0, -85 * s); ctx.lineTo(80 * s, 60 * s); ctx.lineTo(-80 * s, 60 * s);
  ctx.closePath(); ctx.fill(); ctx.stroke();
  latin('!', 0, 8 * s, 92 * s, C.ink, 'center', 900);
  ctx.restore();
}
function labelPill(s, x, y, tx, ty, p, dark) {
  const a = eob(seg(p, 0.15, 0.45));
  if (a <= 0) return;
  ctx.save(); ctx.globalAlpha = clamp(a, 0, 1);
  if (tx != null) line(x, y + 34, tx, ty, dark ? C.cream : C.ink, 5);
  ctx.font = '800 44px "Noto Sans Arabic",Arial,sans-serif';
  const w = ctx.measureText(s).width + 64;
  ctx.fillStyle = dark ? 'rgba(20,20,26,0.92)' : '#fff';
  rr(x - w / 2, y - 42, w, 84, 42); ctx.fill();
  ctx.strokeStyle = C.gold; ctx.lineWidth = 4; rr(x - w / 2, y - 42, w, 84, 42); ctx.stroke();
  text(s, x, y + 2, 44, dark ? C.cream : C.maroon);
  ctx.restore();
}

/* ---------- faces & characters ---------- */
/* emotion: neutral|happy|worried|scared|sad|shock|pain|determined|sleepy */
function face(x, y, r, emotion, t, talking, look) {
  const lk = look || [0, 0];
  const blink = (t % 3.4) > 3.28;
  const browY = emotion === 'shock' || emotion === 'scared' ? -0.52
    : emotion === 'worried' || emotion === 'sad' || emotion === 'pain' ? -0.34 : -0.42;
  ctx.strokeStyle = C.ink; ctx.lineWidth = r * 0.075; ctx.lineCap = 'round';
  [-1, 1].forEach(s => {
    const tilt = (emotion === 'worried' || emotion === 'sad') ? -s * 0.16
      : emotion === 'determined' || emotion === 'pain' ? s * 0.18 : 0;
    ctx.beginPath();
    ctx.moveTo(x + s * r * 0.16, y + r * (browY + tilt));
    ctx.lineTo(x + s * r * 0.52, y + r * (browY - tilt));
    ctx.stroke();
  });
  [-1, 1].forEach(s => {
    const ex = x + s * r * 0.34 + lk[0] * r * 0.1, ey = y - r * 0.12 + lk[1] * r * 0.08;
    if (blink || emotion === 'sleepy') line(ex - r * 0.14, ey, ex + r * 0.14, ey, C.ink, r * 0.07);
    else {
      ell(ex, ey, r * 0.16, r * (emotion === 'shock' || emotion === 'scared' ? 0.22 : 0.17), '#fff');
      circ(ex + lk[0] * r * 0.05, ey + lk[1] * r * 0.04, r * 0.075, C.ink);
      circ(ex + lk[0] * r * 0.05 + r * 0.03, ey - r * 0.03, r * 0.028, '#fff');
    }
  });
  // nose
  ctx.strokeStyle = 'rgba(26,26,30,0.55)'; ctx.lineWidth = r * 0.05;
  ctx.beginPath(); ctx.moveTo(x + r * 0.04, y + r * 0.05);
  ctx.quadraticCurveTo(x - r * 0.06, y + r * 0.24, x + r * 0.05, y + r * 0.3); ctx.stroke();
  // mouth
  const my = y + r * 0.52, ap = typeof talking === 'number' ? talking : (talking ? 0.7 : 0), open = ap * 0.24;
  ctx.strokeStyle = C.ink; ctx.lineWidth = r * 0.075;
  if (open > 0.02 || emotion === 'shock') {
    ell(x, my, r * 0.2, r * Math.max(open, emotion === 'shock' ? 0.24 : 0.05), '#7A2E2E');
    ell(x, my + r * 0.08, r * 0.12, r * 0.06, C.pink);
  } else if (emotion === 'happy') {
    ctx.beginPath(); ctx.arc(x, my - r * 0.12, r * 0.34, 0.15 * Math.PI, 0.85 * Math.PI); ctx.stroke();
  } else if (emotion === 'sad' || emotion === 'worried' || emotion === 'pain') {
    ctx.beginPath(); ctx.arc(x, my + r * 0.34, r * 0.3, 1.15 * Math.PI, 1.85 * Math.PI); ctx.stroke();
  } else if (emotion === 'determined') {
    line(x - r * 0.24, my, x + r * 0.24, my, C.ink, r * 0.075);
  } else {
    ctx.beginPath(); ctx.arc(x, my - r * 0.08, r * 0.26, 0.2 * Math.PI, 0.8 * Math.PI); ctx.stroke();
  }
  ell(x - r * 0.62, y + r * 0.34, r * 0.16, r * 0.1, 'rgba(229,122,138,0.5)');
  ell(x + r * 0.62, y + r * 0.34, r * 0.16, r * 0.1, 'rgba(229,122,138,0.5)');
}
/* دكتور ميدبرو — white coat, teal scrubs, stethoscope, waving/pointing arm. */
function doctor(x, y, s, o) {
  o = o || {};
  ctx.save(); ctx.translate(x, y); ctx.scale(s, s);
  ctx.fillStyle = '#fff'; ctx.strokeStyle = C.ink; ctx.lineWidth = 8;
  rr(-98, -40, 196, 340, 55); ctx.fill(); ctx.stroke();
  ctx.fillStyle = C.teal; ctx.beginPath();
  ctx.moveTo(-55, -35); ctx.lineTo(0, 125); ctx.lineTo(55, -35); ctx.lineTo(25, -35);
  ctx.lineTo(0, 45); ctx.lineTo(-25, -35); ctx.closePath(); ctx.fill();
  ctx.strokeStyle = C.red; ctx.lineWidth = 13; ctx.lineCap = 'round';
  ctx.beginPath(); ctx.moveTo(-55, 10); ctx.quadraticCurveTo(-72, 135, -15, 168); ctx.stroke();
  circ(-8, 182, 24, C.gold);
  ctx.strokeStyle = C.ink; ctx.lineWidth = 6; ctx.beginPath(); ctx.arc(-8, 182, 24, 0, 7); ctx.stroke();
  circ(0, -145, 94, C.skin);
  ctx.strokeStyle = C.ink; ctx.lineWidth = 8; ctx.beginPath(); ctx.arc(0, -145, 94, 0, 7); ctx.stroke();
  ctx.fillStyle = C.ink; ctx.beginPath(); ctx.arc(0, -205, 96, Math.PI, 0); ctx.fill();
  face(0, -138, 88, o.emotion || 'happy', o.t || 0, o.talking, o.look);
  // arms: point (to his left, viewer right) / wave / down
  ctx.strokeStyle = C.skin; ctx.lineWidth = 34; ctx.lineCap = 'round';
  let hx = 150, hy = 190;
  if (o.arm === 'point') { hx = 235; hy = -60; }
  if (o.arm === 'wave') { hx = 195; hy = -120 + Math.sin((o.t || 0) * 9) * 26; }
  ctx.beginPath(); ctx.moveTo(88, 30); ctx.quadraticCurveTo(150, 40, hx, hy); ctx.stroke();
  circ(hx, hy, 27, C.skin);
  ctx.beginPath(); ctx.moveTo(-88, 30); ctx.lineTo(-140, 185); ctx.stroke();
  circ(-140, 195, 26, C.skin);
  ctx.restore();
}
/* Flat hero (Inside Out / Tall Tale): round head, tee, pants, reacting. */
function hero(x, y, s, o) {
  o = o || {};
  const bob = Math.sin((o.t || 0) * 3.2) * 7;
  ctx.save(); ctx.translate(x, y + bob); ctx.scale(s, s);
  ctx.strokeStyle = C.ink; ctx.lineWidth = 30; ctx.lineCap = 'round';
  const step = o.walk ? Math.sin((o.t || 0) * 9) * 55 : 0;
  ctx.beginPath(); ctx.moveTo(-32, 190); ctx.lineTo(-45 + step, 330); ctx.stroke();
  ctx.beginPath(); ctx.moveTo(32, 190); ctx.lineTo(45 - step, 330); ctx.stroke();
  ell(-52 + step, 345, 42, 18, C.maroon); ell(52 - step, 345, 42, 18, C.maroon);
  ctx.fillStyle = o.shirt || C.teal; ctx.strokeStyle = C.ink; ctx.lineWidth = 8;
  rr(-88, -30, 176, 235, 48); ctx.fill(); ctx.stroke();
  ctx.strokeStyle = C.skin; ctx.lineWidth = 30;
  let hx = -150, hy = 150;
  if (o.arm === 'point') { hx = -235; hy = -70; }
  if (o.arm === 'wave') { hx = -190; hy = -130 + Math.sin((o.t || 0) * 9) * 24; }
  if (o.arm === 'pain') { hx = -95; hy = 235; }
  ctx.beginPath(); ctx.moveTo(-80, 25); ctx.quadraticCurveTo(-140, 60, hx, hy); ctx.stroke();
  circ(hx, hy, 25, C.skin);
  ctx.beginPath(); ctx.moveTo(80, 25); ctx.lineTo(145, 155); ctx.stroke();
  circ(145, 165, 25, C.skin);
  circ(0, -140, 92, C.skin);
  ctx.strokeStyle = C.ink; ctx.lineWidth = 8; ctx.beginPath(); ctx.arc(0, -140, 92, 0, 7); ctx.stroke();
  ctx.fillStyle = o.hair || C.ink; ctx.beginPath(); ctx.arc(0, -198, 94, Math.PI, 0); ctx.fill();
  if (o.hat) {
    ctx.fillStyle = o.hat; rr(-105, -245, 210, 42, 20); ctx.fill();
    rr(-68, -320, 136, 85, 26); ctx.fill();
    ctx.strokeStyle = C.ink; ctx.lineWidth = 7; rr(-105, -245, 210, 42, 20); ctx.stroke();
  }
  face(0, -133, 86, o.emotion || 'neutral', o.t || 0, o.talking, o.look);
  ctx.restore();
}

/* ---------- organs (flat vector, x-ray friendly) ---------- */
function boneShape(x, y, w, h, rot) {
  ctx.save(); ctx.translate(x, y); ctx.rotate(rot);
  ctx.fillStyle = C.bone; ctx.strokeStyle = C.ink; ctx.lineWidth = 10;
  ctx.beginPath(); ctx.moveTo(-w / 2, -h / 2); ctx.lineTo(w / 2, -h / 2);
  ctx.lineTo(w * 0.32, h / 2); ctx.quadraticCurveTo(0, h / 2 + 45, -w * 0.32, h / 2);
  ctx.closePath(); ctx.fill(); ctx.stroke();
  ctx.beginPath(); ctx.arc(-w / 2, -h / 2, 56, 0, 7); ctx.arc(w / 2, -h / 2, 56, 0, 7);
  ctx.fill(); ctx.stroke(); ctx.restore();
}
function heartShape(x, y, s, beat, fill) {
  const b = 1 + 0.09 * Math.pow(Math.max(Math.sin(beat * 5.2), 0), 3);
  ctx.save(); ctx.translate(x, y); ctx.scale(s * b, s * b);
  ctx.fillStyle = fill || C.red; ctx.strokeStyle = C.ink; ctx.lineWidth = 9;
  ctx.beginPath();
  ctx.moveTo(0, 150);
  ctx.bezierCurveTo(-190, 30, -150, -130, -62, -130);
  ctx.bezierCurveTo(-18, -130, 0, -95, 0, -70);
  ctx.bezierCurveTo(0, -95, 18, -130, 62, -130);
  ctx.bezierCurveTo(150, -130, 190, 30, 0, 150);
  ctx.closePath(); ctx.fill(); ctx.stroke();
  ctx.strokeStyle = 'rgba(255,255,255,0.65)'; ctx.lineWidth = 13; ctx.lineCap = 'round';
  ctx.beginPath(); ctx.moveTo(-88, -58); ctx.quadraticCurveTo(-118, 5, -70, 62); ctx.stroke();
  ctx.restore();
}
function lungsShape(x, y, s, breath) {
  const b = 1 + 0.07 * Math.sin(breath * 2.4);
  ctx.save(); ctx.translate(x, y); ctx.scale(s * b, s);
  [-1, 1].forEach(sd => {
    ctx.fillStyle = C.pink; ctx.strokeStyle = C.ink; ctx.lineWidth = 9;
    ctx.beginPath();
    ctx.moveTo(sd * 28, -150);
    ctx.bezierCurveTo(sd * 165, -140, sd * 195, 40, sd * 160, 165);
    ctx.quadraticCurveTo(sd * 80, 205, sd * 34, 150);
    ctx.closePath(); ctx.fill(); ctx.stroke();
    ctx.strokeStyle = 'rgba(255,255,255,0.6)'; ctx.lineWidth = 9;
    ctx.beginPath(); ctx.moveTo(sd * 40, -90);
    ctx.quadraticCurveTo(sd * 95, -10, sd * 80, 110); ctx.stroke();
  });
  ctx.strokeStyle = C.bone; ctx.lineWidth = 30; ctx.lineCap = 'round';
  ctx.beginPath(); ctx.moveTo(0, -235); ctx.lineTo(0, -105); ctx.stroke();
  ctx.restore();
}
function stomachShape(x, y, s, pulse) {
  const b = 1 + 0.05 * Math.sin(pulse * 4);
  ctx.save(); ctx.translate(x, y); ctx.scale(s * b, s);
  ctx.fillStyle = C.pink; ctx.strokeStyle = C.ink; ctx.lineWidth = 10;
  ctx.beginPath();
  ctx.moveTo(-45, -190); ctx.quadraticCurveTo(95, -185, 105, -60);
  ctx.bezierCurveTo(185, 35, 120, 185, -25, 185);
  ctx.bezierCurveTo(-175, 185, -205, 30, -120, -55);
  ctx.quadraticCurveTo(-70, -105, -45, -190);
  ctx.closePath(); ctx.fill(); ctx.stroke();
  ctx.fillStyle = 'rgba(255,212,59,0.75)';
  ctx.beginPath(); ctx.ellipse(-5, 105, 118, 58, 0, 0, Math.PI); ctx.fill();
  [-70, -15, 45].forEach((bx, i) =>
    circ(bx, 70 - ((pulse * 55 + i * 37) % 95), 13 + i * 4, 'rgba(255,255,255,0.75)'));
  ctx.restore();
}
function brainShape(x, y, s, t) {
  ctx.save(); ctx.translate(x, y); ctx.scale(s, s);
  ctx.fillStyle = '#F2A7B8'; ctx.strokeStyle = C.ink; ctx.lineWidth = 10;
  ctx.beginPath();
  ctx.arc(-78, -28, 88, Math.PI * 0.55, Math.PI * 1.75);
  ctx.arc(0, -88, 92, Math.PI, Math.PI * 2.02);
  ctx.arc(82, -25, 86, Math.PI * 1.28, Math.PI * 0.5);
  ctx.quadraticCurveTo(60, 105, 0, 100);
  ctx.quadraticCurveTo(-70, 108, -108, 55);
  ctx.closePath(); ctx.fill(); ctx.stroke();
  ctx.strokeStyle = 'rgba(110,20,35,0.55)'; ctx.lineWidth = 10; ctx.lineCap = 'round';
  [[-95, -60, -35, -95], [-30, -10, 35, -45], [45, 35, 105, 5], [-85, 45, -25, 65]]
    .forEach(([a, b, c, d]) => {
      ctx.beginPath(); ctx.moveTo(a, b); ctx.quadraticCurveTo((a + c) / 2, b - 38, c, d); ctx.stroke();
    });
  const spark = 0.5 + 0.5 * Math.sin(t * 6);
  circ(28, -55, 14 + spark * 9, C.gold2);
  ctx.restore();
}
function kneeShape(x, y, s, state, p, t) {
  ctx.save(); ctx.translate(x, y); ctx.scale(s, s);
  const shift = state === 'shift' ? eo(p) * 55 : 0;
  boneShape(0, -240, 330, 390, 0.05);
  boneShape(shift, 250, 300, 430, Math.PI + 0.03);
  ctx.fillStyle = C.bone; ctx.strokeStyle = C.ink; ctx.lineWidth = 9;
  ctx.beginPath(); ctx.ellipse(-205, 0, 72, 105, 0.15, 0, 7); ctx.fill(); ctx.stroke();
  ctx.lineCap = 'round';
  if (state === 'torn' || state === 'swell' || state === 'shift') {
    const gap = state === 'torn' ? eo(seg(p, 0.05, 0.45)) * 70 : 46;
    ctx.strokeStyle = C.red; ctx.lineWidth = 40;
    ctx.beginPath(); ctx.moveTo(-55, -70); ctx.lineTo(5 - gap * 0.3, -8 - gap * 0.25); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(95, 85); ctx.lineTo(42 + gap * 0.3, 32 + gap * 0.25); ctx.stroke();
    if (state === 'torn') redX(18, 12, 0.9, seg(p, 0.35, 0.55));
  } else {
    ctx.strokeStyle = C.gold2; ctx.lineWidth = 42;
    ctx.beginPath(); ctx.moveTo(-55, -70); ctx.quadraticCurveTo(35, 0, 95, 85); ctx.stroke();
    ctx.strokeStyle = C.gold; ctx.lineWidth = 16;
    ctx.beginPath(); ctx.moveTo(-55, -70); ctx.quadraticCurveTo(35, 0, 95, 85); ctx.stroke();
  }
  if (state === 'swell') {
    const a = eo(p);
    ell(-190, 30, 120 * a + 30, 180 * a + 40, `rgba(229,122,138,${0.45 * a})`);
  }
  if (state === 'shift') {
    ctx.strokeStyle = C.gold2; ctx.lineWidth = 20;
    ctx.beginPath(); ctx.moveTo(180, 250); ctx.lineTo(330, 250); ctx.stroke();
    ctx.fillStyle = C.gold2; ctx.beginPath();
    ctx.moveTo(330, 250); ctx.lineTo(275, 210); ctx.lineTo(275, 290); ctx.closePath(); ctx.fill();
  }
  ctx.restore();
}
function organByName(name, x, y, s, scene, p, t) {
  const state = (scene.visual && scene.visual.state) || 'normal';
  if (name === 'heart') heartShape(x, y, s, t);
  else if (name === 'lungs') lungsShape(x, y, s, t);
  else if (name === 'stomach') stomachShape(x, y, s, t);
  else if (name === 'brain') brainShape(x, y, s, t);
  else if (name === 'knee') kneeShape(x, y, s, state, p, t);
  else { // generic body silhouette with highlighted zone
    circ(x, y - 300 * s, 92 * s, C.skin);
    ctx.fillStyle = 'rgba(79,209,232,0.28)'; ctx.strokeStyle = C.cyan; ctx.lineWidth = 7;
    rr(x - 130 * s, y - 195 * s, 260 * s, 470 * s, 90 * s); ctx.fill(); ctx.stroke();
    const pulse = 1 + 0.12 * Math.sin(t * 5);
    circ(x, y + 10 * s, 78 * s * pulse, 'rgba(214,40,57,0.8)');
    circ(x, y + 10 * s, 40 * s, C.gold2);
    line(x - 130 * s, y - 120 * s, x - 215 * s, y + 130 * s, 'rgba(79,209,232,0.7)', 42 * s);
    line(x + 130 * s, y - 120 * s, x + 215 * s, y + 130 * s, 'rgba(79,209,232,0.7)', 42 * s);
    line(x - 62 * s, y + 275 * s, x - 78 * s, y + 480 * s, 'rgba(79,209,232,0.7)', 48 * s);
    line(x + 62 * s, y + 275 * s, x + 78 * s, y + 480 * s, 'rgba(79,209,232,0.7)', 48 * s);
  }
}
function checklist(items, x, y, p, dark) {
  items.forEach((s, i) => {
    const yy = y + i * 168, a = eo(seg(p, i * 0.2, i * 0.2 + 0.3));
    if (a <= 0) return;
    ctx.save(); ctx.globalAlpha = a; ctx.translate(x, yy); ctx.scale(a, a);
    ctx.fillStyle = dark ? 'rgba(20,20,26,0.92)' : '#fff';
    rr(-300, -62, 600, 124, 32); ctx.fill();
    ctx.strokeStyle = C.gold; ctx.lineWidth = 4; rr(-300, -62, 600, 124, 32); ctx.stroke();
    circ(225, 0, 38, C.teal); checkMark(225, 0, 0.85);
    text(s, -35, 0, 52, dark ? C.cream : C.ink);
    ctx.restore();
  });
}
function sceneItems(scene) {
  const v = scene.visual || {};
  if (Array.isArray(v.items) && v.items.length) return v.items.slice(0, 4);
  return [scene.termAr || 'النقطة الأولى', 'الفحص', 'خطة العلاج'];
}

/* ---------- scene-matched diagrams ----------
   visual in scripts is an Arabic description string; termEn/termAr carry
   the topic. Map keywords -> a drawn diagram that matches the spoken
   content, animated with scene progress p / time t. Never empty board. */
const DIAGRAM_RULES = [
  ['sunscreen', /sunscreen|broad spectrum|واقي الشمس|واقي شمس/i],
  ['sun-uv', /\buv[ab]?\b|ultraviolet|الأشعة فوق|غيمة|غيوم|شمس/i],
  ['skin', /skin|collagen|striae|جلد|كولاجين|تجاعيد/i],
  ['ecg', /electrocardiogram|ecg|atrial|chaotic electrical|rate control|أذين|تخطيط القلب|irregular pulse|نبض غير/i],
  ['valve', /valve|صمام/i],
  ['artery', /artery|atherosclerosis|plaque|thrombus|clot|vaso|شريان|لويحة|خثرة|جلطة|انسداد الأوعية/i],
  ['heart', /heart|cardiac|angina|palpitation|tachycardia|myocardial|ischemia|body city|قلب|ذبحة|خفقان/i],
  ['bp', /blood pressure|\bbp\b|hypertension|ضغط الدم|مقياس ضغط/i],
  ['lungs', /lung|alveol|breath|respiratory|hypoxia|oxygen|carbon dioxide|diffusion|surfactant|diaphragm|blackout|gas exchange|concentration gradient|حجاب حاجز|إغماء|رئة|حويصل|تنفس|أكسجين/i],
  ['airway', /choking|heimlich|foreign body|abdominal thrust|back blow|cough|alternating maneuver|saving a life|سعال|اختناق|مجرى الهواء|هايمليخ/i],
  ['stomach', /gastric|stomach|mucus|mucosal|ulcer|معدة|مخاط|قرحة/i],
  ['colon', /colon|constipation|bloating|انتفاخ|قولون|إمساك|أمعاء/i],
  ['kidney', /kidney|renal|glomerul|كلية|كلى|كبيب/i],
  ['bladder', /bladder|urinary|hematuria|urinalysis|cystoscopy|مثانة|بول|حصاة/i],
  ['liver', /hepatitis|liver|كبد/i],
  ['brain', /brain|stroke|alarm system|دماغ|سكتة/i],
  ['sleep', /sleep|rem |atonia|hallucination|inability to move|episode resolution|نوم|شلل النوم|يقظة/i],
  ['bone', /bone|osteoporosis|fracture|hip|shortened.*leg|rotated leg|عظم|هشاشة|كسر|ورك/i],
  ['blood-cell', /sickle|hemoglobin|hemolysis|anemia|red blood|كرية|هيموغلوبين|فقر الدم|منجل/i],
  ['bacteria', /helicobacter|vibrio|cholera|bacteria|جرثوم|كوليرا|ملوية/i],
  ['virus', /viral|virus|infection|transmission|sharp instrument|انتقال|التهاب|عدوى|فيروس/i],
  ['pump', /pump|waterborne|epidemic|cholera outbreak|miasma|مضخة|وباء|خريطة/i],
  ['glucose', /glucose|insulin|beta cell|sugar|hunger|سكر|أنسولين|جوع|بنكرياس/i],
  ['gland', /adrenal|cortisol|cushing|acth|thyroid|steroid|كظرية|كورتيزول|درقية|هرمون/i],
  ['pill', /pill|medication|drug|nsaid|painkiller|aspirin|anticholinergic|دواء|مسكن|أقراص|كورتيزون/i],
  ['vaccine', /vaccine|vaccin|لقاح/i],
  ['lab', /test|testing|evaluation|follow|measure|recording|فحص|تحليل|تقييم|متابعة|قياس/i],
  ['emergency', /emergency|ambulance|urgent|call|dispatcher|إسعاف|طارئ|هاتف/i],
  ['cpr', /\bcpr\b|aed|resuscitation|إنعاش|مزيل الرجفان/i],
  ['fluid', /fluid|edema|gravity|orthopnea|dyspnea|سوائل|تورم|وذمة|ضيق النفس/i],
  ['pain', /pain|ألم/i],
  ['coffee', /caffeine|coffee|energy drink|كافيين|قهوة|مشروب طاقة/i],
  ['food', /fiber|snack|food|diet|healthy habits|عادات|ألياف|وجبة|طعام/i],
  ['stress', /stress|trauma|ptsd|post-traumatic|anxiety|توتر|صدمة|قلق/i],
  ['therapy', /therapy|rehabilitation|physiotherapy|biofeedback|safe listening|intrusion|avoidance|recovery|تعافي|إصغاء|علاج|تأهيل/i],
  ['family', /inheritance|genetic|family|وراثة|عائلة/i],
  ['hygiene', /hygiene|handwash|نظافة|غسل/i],
  ['shield', /protection|prevention|preventing|حماية|وقاية/i],
  ['warning', /red flag|warning|danger|علامات الخطر|تحذير/i],
  ['muscle', /muscle|pelvic floor|عضلات|حوض/i],
  ['eye', /eye|vision|عين/i],
  ['thermometer', /fever|temperature|حرارة/i],
  ['surgery', /surgery|surgical|جراحة/i],
  ['fall', /fall|home safety|سقوط/i],
  ['clock', /time is muscle|early|زمن|مبكر/i],
];
function sceneDiagram(scene) {
  const v = scene.visual;
  const hay = [scene.termEn, scene.termAr, typeof v === 'string' ? v : '',
    (v && (v.organ || v.label || v.kind)) || ''].join(' ');
  for (const [cat, re] of DIAGRAM_RULES) if (re.test(hay)) return cat;
  return 'term-card';
}
window.__diagramFor = sceneDiagram;
function dSun(x, y, r, t) {
  circ(x, y, r, C.gold2);
  ctx.strokeStyle = C.gold; ctx.lineWidth = r * 0.16; ctx.lineCap = 'round';
  for (let i = 0; i < 8; i++) {
    const a = i * Math.PI / 4 + t * 0.25;
    ctx.beginPath();
    ctx.moveTo(x + Math.cos(a) * r * 1.25, y + Math.sin(a) * r * 1.25);
    ctx.lineTo(x + Math.cos(a) * r * 1.6, y + Math.sin(a) * r * 1.6);
    ctx.stroke();
  }
}
function dCloud(x, y, s, fill) {
  ell(x, y, 95 * s, 52 * s, fill || '#fff');
  ell(x - 62 * s, y + 16 * s, 62 * s, 38 * s, fill || '#fff');
  ell(x + 66 * s, y + 16 * s, 68 * s, 40 * s, fill || '#fff');
}
function dDrop(x, y, s, fill) {
  ctx.fillStyle = fill || '#4FA8E8'; ctx.beginPath();
  ctx.moveTo(x, y - 42 * s);
  ctx.quadraticCurveTo(x + 34 * s, y + 8 * s, x, y + 40 * s);
  ctx.quadraticCurveTo(x - 34 * s, y + 8 * s, x, y - 42 * s);
  ctx.fill();
}
function dPill(x, y, s, rot) {
  ctx.save(); ctx.translate(x, y); ctx.rotate(rot || -0.6);
  ctx.fillStyle = '#fff'; ctx.strokeStyle = C.ink; ctx.lineWidth = 6 * s;
  rr(-78 * s, -34 * s, 156 * s, 68 * s, 34 * s); ctx.fill(); ctx.stroke();
  ctx.save(); ctx.beginPath(); rr(-78 * s, -34 * s, 78 * s, 68 * s, 34 * s); ctx.clip();
  ctx.fillStyle = C.red; ctx.fillRect(-78 * s, -34 * s, 78 * s, 68 * s); ctx.restore();
  ctx.restore();
}
function dShield(x, y, s, fill) {
  ctx.fillStyle = fill || C.teal; ctx.strokeStyle = C.ink; ctx.lineWidth = 7 * s;
  ctx.beginPath();
  ctx.moveTo(x, y - 105 * s); ctx.lineTo(x + 88 * s, y - 68 * s);
  ctx.quadraticCurveTo(x + 92 * s, y + 45 * s, x, y + 112 * s);
  ctx.quadraticCurveTo(x - 92 * s, y + 45 * s, x - 88 * s, y - 68 * s);
  ctx.closePath(); ctx.fill(); ctx.stroke();
  checkMark(x, y + 2 * s, 1.15 * s);
}
function dCell(x, y, s, sickle) {
  if (sickle) {
    ctx.fillStyle = C.red; ctx.beginPath();
    ctx.ellipse(x, y, 78 * s, 34 * s, -0.5, 0, 7); ctx.fill();
    ctx.fillStyle = 'rgba(255,255,255,0.35)';
    ctx.beginPath(); ctx.ellipse(x - 12 * s, y - 8 * s, 46 * s, 16 * s, -0.5, 0, 7); ctx.fill();
  } else {
    ell(x, y, 62 * s, 62 * s, C.red);
    ell(x, y, 30 * s, 30 * s, '#F2A0A0');
  }
}
function dBacteria(x, y, s, t) {
  ctx.save(); ctx.translate(x, y); ctx.rotate(Math.sin(t * 2) * 0.25);
  ctx.fillStyle = '#7BC96F'; ctx.strokeStyle = C.ink; ctx.lineWidth = 6 * s;
  rr(-95 * s, -42 * s, 190 * s, 84 * s, 42 * s); ctx.fill(); ctx.stroke();
  ctx.strokeStyle = '#3E7C3A'; ctx.lineWidth = 7 * s; ctx.lineCap = 'round';
  for (let i = 0; i < 6; i++) {
    const fx = (-70 + i * 28) * s;
    ctx.beginPath(); ctx.moveTo(fx, -42 * s);
    ctx.quadraticCurveTo(fx + 16 * s, -78 * s, fx - 6 * s, -102 * s); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(fx, 42 * s);
    ctx.quadraticCurveTo(fx - 16 * s, 78 * s, fx + 6 * s, 102 * s); ctx.stroke();
  }
  circ(-38 * s, 0, 15 * s, '#DFF2D8'); circ(28 * s, -8 * s, 19 * s, '#DFF2D8');
  ctx.restore();
}
function dKidney(x, y, s) {
  ctx.fillStyle = '#A63D5E'; ctx.strokeStyle = C.ink; ctx.lineWidth = 8 * s;
  ctx.beginPath();
  ctx.moveTo(x + 30 * s, y - 115 * s);
  ctx.bezierCurveTo(x - 105 * s, y - 120 * s, x - 125 * s, y + 95 * s, x + 5 * s, y + 120 * s);
  ctx.bezierCurveTo(x + 78 * s, y + 132 * s, x + 92 * s, y + 55 * s, x + 38 * s, y + 18 * s);
  ctx.bezierCurveTo(x + 88 * s, y - 25 * s, x + 88 * s, y - 105 * s, x + 30 * s, y - 115 * s);
  ctx.closePath(); ctx.fill(); ctx.stroke();
  ctx.strokeStyle = '#F2C4D4'; ctx.lineWidth = 12 * s; ctx.lineCap = 'round';
  ctx.beginPath(); ctx.moveTo(x + 42 * s, y + 8 * s);
  ctx.quadraticCurveTo(x + 95 * s, y + 70 * s, x + 80 * s, y + 155 * s); ctx.stroke();
}
function dBone(x, y, s, rot) {
  ctx.save(); ctx.translate(x, y); ctx.rotate(rot || 0.7);
  ctx.fillStyle = C.bone; ctx.strokeStyle = C.ink; ctx.lineWidth = 8 * s;
  rr(-38 * s, -120 * s, 76 * s, 240 * s, 34 * s); ctx.fill(); ctx.stroke();
  [[-42, -122], [42, -122], [-42, 122], [42, 122]].forEach(([cx, cy]) => {
    circ(cx * s, cy * s, 46 * s, C.bone);
    ctx.strokeStyle = C.ink; ctx.lineWidth = 8 * s;
    ctx.beginPath(); ctx.arc(cx * s, cy * s, 46 * s, 0, 7); ctx.stroke();
  });
  ctx.restore();
}
function dEcg(x, y, s, t, irregular) {
  ctx.strokeStyle = C.red; ctx.lineWidth = 11 * s; ctx.lineCap = 'round'; ctx.lineJoin = 'round';
  ctx.beginPath();
  const pts = irregular
    ? [[-190, 0], [-120, 0], [-95, -80], [-70, 55], [-45, 0], [5, 0], [28, -110], [52, 70], [80, 0], [125, 0], [148, -60], [172, 40], [195, 0]]
    : [[-190, 0], [-110, 0], [-88, -28], [-62, 34], [-38, -105], [-14, 62], [8, 0], [80, 0], [102, -28], [128, 34], [152, -105], [176, 62], [195, 0]];
  const reveal = seg((t % 2.4) / 2.4, 0, 1);
  const n = Math.max(2, Math.floor(pts.length * reveal));
  pts.slice(0, n).forEach(([px, py], i) =>
    i ? ctx.lineTo(x + px * s, y + py * s) : ctx.moveTo(x + px * s, y + py * s));
  ctx.stroke();
}
function drawDiagram(scene, x, y, s, p, t, dark) {
  const cat = sceneDiagram(scene);
  const pop = 0.85 + 0.15 * eob(seg(p, 0, 0.18));
  ctx.save(); ctx.translate(x, y); ctx.scale(s * pop, s * pop);
  const ink = dark ? C.cream : C.ink;
  const flow = (t * 90) % 60;
  switch (cat) {
    case 'sun-uv': {
      dSun(-105, -115, 62, t);
      dCloud(25 + Math.sin(t * 0.7) * 42, -95, 1.05, dark ? '#D8DEE8' : '#fff');
      ctx.strokeStyle = '#8B5CF6'; ctx.lineWidth = 10; ctx.lineCap = 'round';
      [-120, -35, 55, 140].forEach((rx, i) => {
        const hit = seg(p, 0.15 + i * 0.12, 0.55 + i * 0.12);
        ctx.globalAlpha = 0.25 + 0.75 * hit;
        ctx.beginPath(); ctx.moveTo(rx, -30);
        ctx.lineTo(rx + 42, -30 + 150 * hit); ctx.stroke();
      });
      ctx.globalAlpha = 1;
      ctx.fillStyle = C.skin; rr(-185, 128, 370, 62, 26); ctx.fill();
      ctx.fillStyle = 'rgba(214,40,57,0.55)'; rr(-185, 128, 370, 20, 10); ctx.fill();
      latin('UV', 150, -185, 54, '#8B5CF6', 'center', 900);
      break;
    }
    case 'skin': {
      const layers = [['#F2C49B', ''], ['#E57A8A', ''], ['#F7E3A1', '']];
      layers.forEach(([fill], i) => {
        ctx.fillStyle = fill; ctx.strokeStyle = ink; ctx.lineWidth = 5;
        rr(-190, -120 + i * 82, 380, 82, 18); ctx.fill(); ctx.stroke();
      });
      ctx.strokeStyle = 'rgba(110,20,35,0.65)'; ctx.lineWidth = 7; ctx.lineCap = 'round';
      for (let i = 0; i < 4; i++) { // collagen fibres, breaking with progress
        const fy = -5 + i * 26, gap = seg(p, 0.3, 0.9) * 46;
        ctx.beginPath(); ctx.moveTo(-165, fy); ctx.quadraticCurveTo(-60, fy - 16, -gap, fy); ctx.stroke();
        ctx.beginPath(); ctx.moveTo(gap, fy); ctx.quadraticCurveTo(70, fy + 16, 165, fy); ctx.stroke();
      }
      dSun(150, -185, 40, t);
      break;
    }
    case 'sunscreen': {
      dSun(-145, -140, 48, t);
      ctx.strokeStyle = '#8B5CF6'; ctx.lineWidth = 9; ctx.lineCap = 'round';
      [-70, 5, 80].forEach(rx => {
        ctx.beginPath(); ctx.moveTo(rx - 60, -95); ctx.lineTo(rx + 5, -18); ctx.stroke();
      });
      ctx.fillStyle = C.gold2; ctx.strokeStyle = ink; ctx.lineWidth = 8;
      rr(-72, -30, 144, 215, 30); ctx.fill(); ctx.stroke();
      ctx.fillStyle = C.maroon; rr(-46, -78, 92, 52, 14); ctx.fill(); ctx.stroke();
      circ(0, 48, 42, '#fff'); dSun(0, 48, 24, t);
      text('واقي شمس', 0, 138, 44, C.maroon);
      dShield(148, 62, 0.72, C.teal);
      break;
    }
    case 'heart': heartShape(0, 0, 1.05, t); dEcg(0, 178, 0.82, t, false); break;
    case 'ecg': heartShape(-95, -55, 0.62, t); dEcg(10, 95, 1.0, t, true); break;
    case 'valve': {
      ctx.fillStyle = '#C44B5E'; rr(-200, -95, 400, 190, 90); ctx.fill();
      ctx.strokeStyle = ink; ctx.lineWidth = 7; rr(-200, -95, 400, 190, 90); ctx.stroke();
      const openA = 0.25 + 0.75 * Math.abs(Math.sin(t * 2.6));
      ctx.fillStyle = C.cream;
      ctx.save(); ctx.translate(0, -88); ctx.rotate(0.85 * openA);
      rr(-14, 0, 28, 150, 14); ctx.fill(); ctx.restore();
      ctx.save(); ctx.translate(0, 88); ctx.rotate(-0.85 * openA);
      rr(-14, -150, 28, 150, 14); ctx.fill(); ctx.restore();
      ctx.strokeStyle = '#fff'; ctx.lineWidth = 13; ctx.lineCap = 'round';
      [-46, 0, 46].forEach(fy => {
        ctx.beginPath(); ctx.moveTo(-185 + flow, fy);
        ctx.lineTo(-85 + flow, fy); ctx.stroke();
        ctx.beginPath(); ctx.moveTo(45 + flow, fy);
        ctx.lineTo(145 + flow, fy); ctx.stroke();
      });
      break;
    }
    case 'artery': {
      ctx.fillStyle = '#C44B5E'; rr(-205, -100, 410, 200, 95); ctx.fill();
      ctx.strokeStyle = ink; ctx.lineWidth = 7; rr(-205, -100, 410, 200, 95); ctx.stroke();
      ctx.fillStyle = '#F7D154'; // plaque narrowing the lumen
      ell(-35, -88, 105, 52, '#F7D154'); ell(45, 92, 88, 44, '#F7D154');
      for (let i = 0; i < 7; i++) {
        const cx = -185 + ((i * 62 + t * 130) % 380);
        const cy = Math.sin(i * 2.4) * 42;
        if (Math.abs(cx) < 95 && Math.abs(cy) > 30) continue;
        dCell(cx, cy, 0.34, false);
      }
      break;
    }
    case 'bp': {
      circ(0, -10, 138, '#fff');
      ctx.strokeStyle = ink; ctx.lineWidth = 10;
      ctx.beginPath(); ctx.arc(0, -10, 138, 0, 7); ctx.stroke();
      for (let i = 0; i <= 10; i++) {
        const a = Math.PI * 0.75 + i * Math.PI * 1.5 / 10;
        line(Math.cos(a) * 108, -10 + Math.sin(a) * 108,
             Math.cos(a) * 126, -10 + Math.sin(a) * 126, ink, 6);
      }
      const na = Math.PI * 0.75 + (0.45 + 0.4 * Math.sin(t * 1.8)) * Math.PI * 1.5;
      line(0, -10, Math.cos(na) * 102, -10 + Math.sin(na) * 102, C.red, 12);
      circ(0, -10, 17, C.maroon);
      heartShape(0, 168, 0.42, t);
      break;
    }
    case 'lungs': lungsShape(0, -10, 1.05, t);
      [-120, 0, 120].forEach((bx, i) =>
        circ(bx, 168 - ((t * 55 + i * 31) % 70), 15, 'rgba(79,209,232,0.85)'));
      break;
    case 'airway': {
      circ(0, -95, 88, C.skin);
      ctx.strokeStyle = ink; ctx.lineWidth = 8;
      ctx.beginPath(); ctx.arc(0, -95, 88, 0, 7); ctx.stroke();
      face(0, -88, 80, 'scared', t, 0, [0, 0]);
      ctx.strokeStyle = C.pink; ctx.lineWidth = 42; ctx.lineCap = 'round';
      ctx.beginPath(); ctx.moveTo(0, 5); ctx.lineTo(0, 105); ctx.stroke();
      ctx.lineWidth = 26;
      ctx.beginPath(); ctx.moveTo(0, 105); ctx.quadraticCurveTo(-72, 145, -105, 195); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(0, 105); ctx.quadraticCurveTo(72, 145, 105, 195); ctx.stroke();
      circ(0, 48 + Math.sin(t * 5) * 7, 27, C.gold); // stuck object
      redX(0, 48, 0.55, seg(p, 0.25, 0.5));
      break;
    }
    case 'stomach': stomachShape(0, 0, 1.05, t); break;
    case 'colon': {
      ctx.strokeStyle = '#E57A8A'; ctx.lineWidth = 58; ctx.lineCap = 'round';
      ctx.beginPath();
      ctx.moveTo(-150, 150); ctx.lineTo(-150, -95);
      ctx.quadraticCurveTo(-150, -165, -75, -165); ctx.lineTo(85, -165);
      ctx.quadraticCurveTo(155, -165, 155, -90); ctx.lineTo(155, 65);
      ctx.quadraticCurveTo(155, 135, 82, 135); ctx.lineTo(-35, 135);
      ctx.stroke();
      ctx.strokeStyle = 'rgba(110,20,35,0.5)'; ctx.lineWidth = 7;
      for (let i = 0; i < 6; i++) {
        const u = (i / 6 + (t * 0.045) % (1 / 6));
        circ(-150 + u * 305, -165 + Math.sin(u * 9) * 8, 13, C.maroon);
      }
      break;
    }
    case 'kidney': dKidney(-72, -15, 1.0); dKidney(88, -15, -0.82);
      [-40, 30, 95].forEach((dx, i) => dDrop(dx, 150 + Math.sin(t * 3 + i) * 9, 0.62));
      break;
    case 'bladder': {
      ell(0, -25, 128, 138, '#F2A7B8');
      ctx.strokeStyle = ink; ctx.lineWidth = 8;
      ctx.beginPath(); ctx.ellipse(0, -25, 128, 138, 0, 0, 7); ctx.stroke();
      ctx.strokeStyle = '#C98A5E'; ctx.lineWidth = 30; ctx.lineCap = 'round';
      ctx.beginPath(); ctx.moveTo(-72, -128); ctx.quadraticCurveTo(-118, -185, -150, -205); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(72, -128); ctx.quadraticCurveTo(118, -185, 150, -205); ctx.stroke();
      ctx.strokeStyle = '#F2C49B'; ctx.lineWidth = 24;
      ctx.beginPath(); ctx.moveTo(0, 108); ctx.lineTo(0, 185); ctx.stroke();
      dDrop(0, 55 + Math.sin(t * 3.4) * 10, 0.95, '#F7D154');
      break;
    }
    case 'liver': {
      ctx.fillStyle = '#9E3B4E'; ctx.strokeStyle = ink; ctx.lineWidth = 8;
      ctx.beginPath();
      ctx.moveTo(-195, -45);
      ctx.bezierCurveTo(-120, -135, 95, -140, 190, -72);
      ctx.bezierCurveTo(205, 25, 95, 105, -55, 98);
      ctx.bezierCurveTo(-160, 92, -205, 35, -195, -45);
      ctx.closePath(); ctx.fill(); ctx.stroke();
      ell(72, 92, 46, 62, '#7BC96F'); // gallbladder
      ctx.strokeStyle = 'rgba(255,255,255,0.5)'; ctx.lineWidth = 9; ctx.lineCap = 'round';
      ctx.beginPath(); ctx.moveTo(-140, -55); ctx.quadraticCurveTo(-30, -95, 95, -70); ctx.stroke();
      break;
    }
    case 'brain': brainShape(0, -10, 1.15, t);
      ctx.strokeStyle = C.gold; ctx.lineWidth = 9; ctx.lineCap = 'round';
      for (let i = 0; i < 5; i++) {
        const a = -0.4 + i * 0.75, r0 = 168 + Math.sin(t * 4 + i) * 10;
        ctx.beginPath();
        ctx.moveTo(Math.cos(a) * r0, -10 + Math.sin(a) * r0 * 0.8);
        ctx.lineTo(Math.cos(a) * (r0 + 34), -10 + Math.sin(a) * (r0 + 34) * 0.8);
        ctx.stroke();
      }
      break;
    case 'sleep': {
      ctx.fillStyle = '#2A3550'; rr(-205, 55, 410, 92, 30); ctx.fill();
      ctx.fillStyle = '#fff'; rr(-198, 8, 150, 72, 30); ctx.fill();
      circ(-118, 22, 52, C.skin);
      ctx.fillStyle = C.teal; rr(-62, 18, 262, 82, 40); ctx.fill();
      circ(148, -128, 52, C.cream); circ(128, -142, 46, dark ? '#14141C' : C.bg);
      latin('Z', 30, -118 - Math.sin(t * 2) * 8, 62, C.cyan, 'center', 900);
      latin('z', 92, -162 - Math.sin(t * 2 + 1) * 8, 44, C.cyan, 'center', 900);
      break;
    }
    case 'bone': dBone(-58, 0, 1.0, 0.65); dBone(105, 18, 0.72, -0.5);
      ctx.strokeStyle = C.red; ctx.lineWidth = 9; ctx.lineCap = 'round';
      ctx.beginPath(); ctx.moveTo(-92, -52); ctx.lineTo(-58, -8); ctx.lineTo(-88, 38); ctx.stroke();
      break;
    case 'blood-cell': {
      dCell(-105, -72, 1.0, true); dCell(88, -88, 0.88, false);
      dCell(-72, 88, 0.8, false); dCell(105, 78, 0.95, true);
      break;
    }
    case 'bacteria': dBacteria(0, -25, 1.15, t);
      dDrop(0, 138, 0.8); break;
    case 'virus': {
      circ(0, 0, 105, '#9B7EDE');
      ctx.strokeStyle = '#6D4FB8'; ctx.lineWidth = 13; ctx.lineCap = 'round';
      for (let i = 0; i < 10; i++) {
        const a = i * Math.PI / 5 + t * 0.3;
        ctx.beginPath();
        ctx.moveTo(Math.cos(a) * 100, Math.sin(a) * 100);
        ctx.lineTo(Math.cos(a) * 148, Math.sin(a) * 148); ctx.stroke();
        circ(Math.cos(a) * 158, Math.sin(a) * 158, 19, '#C4B0F0');
      }
      circ(-36, -24, 24, '#D9CCF7'); circ(42, 30, 30, '#D9CCF7'); circ(18, -58, 16, '#D9CCF7');
      break;
    }
    case 'pump': {
      ctx.strokeStyle = ink; ctx.lineWidth = 20; ctx.lineCap = 'round';
      ctx.beginPath(); ctx.moveTo(0, 185); ctx.lineTo(0, -95); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(0, -95); ctx.quadraticCurveTo(0, -168, 82, -168); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(82, -168); ctx.lineTo(82, -105); ctx.stroke();
      const pumpA = Math.sin(t * 3.2) * 0.35;
      ctx.save(); ctx.translate(0, -95); ctx.rotate(-0.5 + pumpA);
      line(0, 0, -158, 0, C.red, 17); circ(-168, 0, 21, C.red); ctx.restore();
      ctx.fillStyle = ink; rr(-72, 178, 144, 26, 12); ctx.fill();
      dDrop(82, -52 + ((t * 85) % 62), 0.72);
      dDrop(82, 42 + ((t * 85 + 40) % 62), 0.55);
      break;
    }
    case 'glucose': {
      ctx.fillStyle = '#fff'; ctx.strokeStyle = ink; ctx.lineWidth = 7;
      rr(-88, -150, 176, 300, 42); ctx.fill(); ctx.stroke();
      dCell(0, -52, 0.72, false);
      text('سكر', 0, 62, 58, C.maroon);
      [-58, 0, 58].forEach((dx, i) =>
        circ(dx, 128 + Math.sin(t * 4 + i * 2) * 8, 17, C.gold2));
      break;
    }
    case 'gland': {
      dKidney(-38, 28, 0.95);
      ell(28, -112, 92, 46, '#F2C94C'); // adrenal cap
      ctx.strokeStyle = ink; ctx.lineWidth = 7;
      ctx.beginPath(); ctx.ellipse(28, -112, 92, 46, 0, 0, 7); ctx.stroke();
      [-52, 8, 68].forEach((dx, i) =>
        circ(dx, -168 - ((t * 46 + i * 27) % 58), 14, C.gold2));
      break;
    }
    case 'pill': dPill(-62, -62, 1.15, -0.6); dPill(82, 58, 0.95, 0.45);
      circ(118, -108, 40, C.teal); checkMark(118, -108, 0.95);
      break;
    case 'vaccine': {
      ctx.save(); ctx.rotate(-0.65);
      ctx.fillStyle = 'rgba(200,235,250,0.9)'; ctx.strokeStyle = ink; ctx.lineWidth = 8;
      rr(-42, -128, 84, 215, 18); ctx.fill(); ctx.stroke();
      ctx.fillStyle = C.cyan; rr(-42, -42, 84, 129, 14); ctx.fill();
      line(0, -128, 0, -178, ink, 13); line(-52, -178, 52, -178, ink, 15);
      line(0, 87, 0, 185, ink, 6);
      ctx.restore();
      dShield(128, 92, 0.66, C.teal);
      break;
    }
    case 'lab': {
      [-105, 0, 105].forEach((tx, i) => {
        ctx.fillStyle = 'rgba(210,240,252,0.85)'; ctx.strokeStyle = ink; ctx.lineWidth = 7;
        rr(tx - 38, -138, 76, 285, 34); ctx.fill(); ctx.stroke();
        ctx.fillStyle = [C.red, C.gold2, C.teal][i];
        const lvl = 92 + Math.sin(t * 2.4 + i * 2) * 14;
        rr(tx - 38, 147 - lvl, 76, lvl, 30); ctx.fill();
        circ(tx + Math.sin(t * 5 + i) * 12, 92 - ((t * 52 + i * 34) % 80), 10, 'rgba(255,255,255,0.8)');
      });
      break;
    }
    case 'emergency': case 'cpr': {
      ctx.fillStyle = '#fff'; ctx.strokeStyle = ink; ctx.lineWidth = 8;
      rr(-198, -62, 300, 150, 26); ctx.fill(); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(102, -22); ctx.lineTo(168, -22);
      ctx.lineTo(198, 42); ctx.lineTo(198, 88); ctx.lineTo(102, 88); ctx.closePath();
      ctx.fill(); ctx.stroke();
      ctx.fillStyle = C.cyan; rr(118, -8, 52, 46, 10); ctx.fill();
      ctx.fillStyle = C.red; rr(-72, -38, 30, 92, 8); ctx.fill(); rr(-103, -7, 92, 30, 8); ctx.fill();
      circ(-118, 96, 40, ink); circ(-118, 96, 18, '#fff');
      circ(118, 96, 40, ink); circ(118, 96, 18, '#fff');
      const flash = Math.sin(t * 9) > 0;
      circ(-118, -92, 25, flash ? C.red : '#7A2E2E');
      circ(-38, -92, 25, flash ? '#2E4A7A' : C.cyan);
      break;
    }
    case 'fluid': {
      [-125, 0, 125].forEach((dx, i) =>
        dDrop(dx, -62 + Math.sin(t * 3 + i * 2.1) * 16, 1.05 - i * 0.14));
      ctx.strokeStyle = '#4FA8E8'; ctx.lineWidth = 15; ctx.lineCap = 'round';
      ctx.beginPath();
      for (let i = 0; i <= 24; i++) {
        const wx = -195 + i * 16.25, wy = 118 + Math.sin(i * 0.9 + t * 4) * 17;
        i ? ctx.lineTo(wx, wy) : ctx.moveTo(wx, wy);
      }
      ctx.stroke();
      break;
    }
    case 'pain': {
      circ(0, -128, 62, C.skin);
      ctx.fillStyle = 'rgba(79,209,232,0.35)'; ctx.strokeStyle = C.cyan; ctx.lineWidth = 6;
      rr(-72, -58, 144, 225, 58); ctx.fill(); ctx.stroke();
      const pulse = 1 + 0.16 * Math.sin(t * 6);
      circ(-38, 22, 44 * pulse, 'rgba(214,40,57,0.85)');
      circ(-38, 22, 20, C.gold2);
      ctx.strokeStyle = C.red; ctx.lineWidth = 8; ctx.lineCap = 'round';
      for (let i = 0; i < 6; i++) {
        const a = i * Math.PI / 3 + 0.4;
        ctx.beginPath();
        ctx.moveTo(-38 + Math.cos(a) * 58, 22 + Math.sin(a) * 58);
        ctx.lineTo(-38 + Math.cos(a) * 84, 22 + Math.sin(a) * 84); ctx.stroke();
      }
      break;
    }
    case 'coffee': {
      ctx.fillStyle = '#fff'; ctx.strokeStyle = ink; ctx.lineWidth = 8;
      rr(-105, -72, 210, 185, 30); ctx.fill(); ctx.stroke();
      ctx.beginPath(); ctx.arc(138, 18, 52, -1.25, 1.25); ctx.stroke();
      ctx.fillStyle = '#6B4226'; ell(0, -72, 105, 24, '#6B4226');
      ctx.strokeStyle = 'rgba(140,140,150,0.85)'; ctx.lineWidth = 10; ctx.lineCap = 'round';
      [-48, 0, 48].forEach((sx, i) => {
        ctx.beginPath(); ctx.moveTo(sx, -118);
        ctx.quadraticCurveTo(sx + Math.sin(t * 3 + i) * 20, -162, sx, -205); ctx.stroke();
      });
      heartShape(0, 28, 0.4, t * 1.7);
      break;
    }
    case 'food': {
      circ(0, 42, 148, '#fff');
      ctx.strokeStyle = ink; ctx.lineWidth = 8;
      ctx.beginPath(); ctx.arc(0, 42, 148, 0, 7); ctx.stroke();
      circ(0, 42, 104, '#F3EAD3');
      [[-52, 2, '#7BC96F'], [38, -18, '#E57A8A'], [8, 72, '#F2C94C'],
       [-68, 78, '#F2994A'], [72, 62, '#7BC96F']].forEach(([fx, fy, fill]) =>
        ell(fx, fy, 42, 28, fill, fx * 0.02));
      ctx.strokeStyle = '#3E7C3A'; ctx.lineWidth = 11; ctx.lineCap = 'round';
      ctx.beginPath(); ctx.moveTo(-8, -118); ctx.quadraticCurveTo(28, -168, 72, -158); ctx.stroke();
      break;
    }
    case 'stress': {
      brainShape(-38, -28, 0.92, t);
      ctx.fillStyle = C.gold2; ctx.strokeStyle = ink; ctx.lineWidth = 6;
      ctx.beginPath();
      ctx.moveTo(128, -168); ctx.lineTo(72, -38); ctx.lineTo(122, -38);
      ctx.lineTo(82, 82); ctx.lineTo(178, -72); ctx.lineTo(124, -72);
      ctx.closePath(); ctx.fill(); ctx.stroke();
      break;
    }
    case 'therapy': {
      circ(-88, -72, 56, C.skin); circ(92, -72, 56, C.skin2);
      ctx.fillStyle = C.teal; rr(-152, -12, 128, 150, 44); ctx.fill();
      ctx.fillStyle = C.maroon2; rr(28, -12, 128, 150, 44); ctx.fill();
      face(-88, -66, 50, 'happy', t, 0, [1, 0]);
      face(92, -66, 50, 'neutral', t, 0, [-1, 0]);
      heartShape(2, -168 + Math.sin(t * 2.6) * 9, 0.42, t);
      break;
    }
    case 'family': {
      [[-118, 118, C.teal], [118, 118, C.maroon2], [0, 138, C.gold]].forEach(([fx, fy, fill], i) => {
        circ(fx, fy - 128, i === 2 ? 44 : 56, C.skin);
        ctx.fillStyle = fill; rr(fx - 52, fy - 68, 104, 128, 40); ctx.fill();
      });
      ctx.strokeStyle = ink; ctx.lineWidth = 7; ctx.setLineDash([12, 10]);
      ctx.beginPath(); ctx.moveTo(-118, -72); ctx.lineTo(0, -108); ctx.lineTo(118, -72); ctx.stroke();
      ctx.setLineDash([]);
      heartShape(0, -158, 0.4, t);
      break;
    }
    case 'hygiene': {
      ell(-62, 28, 74, 104, C.skin, 0.35); ell(62, 28, 74, 104, C.skin2, -0.35);
      [[-92, -88, 34], [-18, -128, 44], [66, -96, 36], [8, -52, 27], [112, -34, 24]]
        .forEach(([bx, by, br], i) => {
          ctx.strokeStyle = '#4FA8E8'; ctx.lineWidth = 7;
          ctx.beginPath(); ctx.arc(bx, by + Math.sin(t * 3 + i) * 9, br, 0, 7); ctx.stroke();
          circ(bx - br * 0.35, by - br * 0.35 + Math.sin(t * 3 + i) * 9, br * 0.2, 'rgba(255,255,255,0.85)');
        });
      break;
    }
    case 'shield': dShield(0, 0, 1.45, C.teal); break;
    case 'warning': warningSign(0, -18, 1.55, Math.max(p, 0.35));
      text('انتبه', 0, 168, 58, C.red); break;
    case 'muscle': {
      ctx.strokeStyle = C.skin; ctx.lineWidth = 74; ctx.lineCap = 'round';
      ctx.beginPath(); ctx.moveTo(-148, 148); ctx.quadraticCurveTo(-128, -28, -28, -72); ctx.stroke();
      ell(-72, -58, 82, 64, C.skin, -0.5);
      ctx.strokeStyle = C.skin; ctx.lineWidth = 58;
      ctx.beginPath(); ctx.moveTo(-28, -72); ctx.quadraticCurveTo(72, -138, 128, -62); ctx.stroke();
      circ(142, -42, 40, C.skin);
      ctx.strokeStyle = 'rgba(214,40,57,0.7)'; ctx.lineWidth = 8;
      ctx.beginPath(); ctx.arc(-72, -58, 96 + Math.sin(t * 5) * 8, 0, 7); ctx.stroke();
      break;
    }
    case 'eye': {
      ell(0, 0, 185, 108, '#fff');
      ctx.strokeStyle = ink; ctx.lineWidth = 9;
      ctx.beginPath(); ctx.ellipse(0, 0, 185, 108, 0, 0, 7); ctx.stroke();
      circ(Math.sin(t * 1.7) * 42, 0, 66, '#5B8C5A');
      circ(Math.sin(t * 1.7) * 42, 0, 31, ink);
      circ(Math.sin(t * 1.7) * 42 + 16, -18, 11, '#fff');
      break;
    }
    case 'thermometer': {
      ctx.fillStyle = '#fff'; ctx.strokeStyle = ink; ctx.lineWidth = 8;
      rr(-34, -185, 68, 300, 34); ctx.fill(); ctx.stroke();
      circ(0, 138, 66, C.red);
      ctx.strokeStyle = ink; ctx.beginPath(); ctx.arc(0, 138, 66, 0, 7); ctx.stroke();
      ctx.fillStyle = C.red;
      const lvl = 150 + Math.sin(t * 2.2) * 36;
      rr(-15, 138 - lvl, 30, lvl, 15); ctx.fill();
      break;
    }
    case 'surgery': {
      dBone(0, 0, 1.0, 0.25);
      ctx.fillStyle = '#B8C4CE'; ctx.strokeStyle = ink; ctx.lineWidth = 7;
      rr(-118, -24, 236, 48, 22); ctx.fill(); ctx.stroke();
      [-72, 0, 72].forEach(sx => circ(sx, 0, 13, ink));
      break;
    }
    case 'fall': {
      ctx.fillStyle = '#D9BE8C'; rr(-205, 128, 410, 42, 16); ctx.fill();
      ctx.strokeStyle = ink; ctx.lineWidth = 15; ctx.lineCap = 'round';
      ctx.beginPath(); ctx.moveTo(-128, 128); ctx.lineTo(-128, -118); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(128, 128); ctx.lineTo(128, -118); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(-128, -58); ctx.lineTo(128, -58); ctx.stroke();
      circ(0, -128, 52, C.skin);
      ctx.fillStyle = C.teal; rr(-54, -72, 108, 150, 42); ctx.fill();
      dShield(150, -148, 0.52, C.green);
      break;
    }
    case 'clock': {
      circ(0, 0, 142, '#fff');
      ctx.strokeStyle = ink; ctx.lineWidth = 11;
      ctx.beginPath(); ctx.arc(0, 0, 142, 0, 7); ctx.stroke();
      const ha = -Math.PI / 2 + (t % 12) / 12 * Math.PI * 2;
      const ma = -Math.PI / 2 + (t % 2) / 2 * Math.PI * 2;
      line(0, 0, Math.cos(ha) * 72, Math.sin(ha) * 72, ink, 15);
      line(0, 0, Math.cos(ma) * 112, Math.sin(ma) * 112, C.red, 10);
      circ(0, 0, 15, C.maroon);
      break;
    }
    default: { // term-card fallback: big labelled card, never abstract
      ctx.fillStyle = dark ? 'rgba(20,20,26,0.92)' : '#fff';
      ctx.strokeStyle = C.gold; ctx.lineWidth = 8;
      rr(-205, -155, 410, 310, 40); ctx.fill(); ctx.stroke();
      circ(0, -72, 54, C.teal); checkMark(0, -72, 1.25);
      const term = scene.termAr || scene.termEn || '';
      text(term, 0, 42, term.length > 18 ? 46 : 60, dark ? C.cream : C.maroon);
      if (scene.termEn) latin(scene.termEn, 0, 112, 34, C.teal, 'center', 700);
    }
  }
  ctx.restore();
  return cat;
}

/* ================= STYLE 1: Inside Out (x-ray organ) ================= */
function styleInsideOut(scene, idx, p, t) {
  ctx.fillStyle = C.bg; ctx.fillRect(0, 0, W, H);
  header(false); termCard(scene, p);
  const v = scene.visual || {};
  // x-ray panel
  ctx.fillStyle = '#102A33'; rr(300, 390, 640, 880, 48); ctx.fill();
  ctx.strokeStyle = C.cyan; ctx.lineWidth = 6; rr(300, 390, 640, 880, 48); ctx.stroke();
  ctx.fillStyle = 'rgba(79,209,232,0.12)';
  for (let i = 0; i < 7; i++) ctx.fillRect(335, 440 + i * 118, 570, 3);
  const scan = 420 + ((t * 150) % 800);
  ctx.fillStyle = 'rgba(79,209,232,0.25)'; ctx.fillRect(320, scan, 600, 16);
  const zoom = 1 + 0.05 * eio(p);
  if (v.kind === 'checklist') checklist(sceneItems(scene), 620, 600, p, true);
  else drawDiagram(scene, 620, 835, 1.02 * zoom, p, t, true);
  if (v.kind === 'mri') {
    ctx.strokeStyle = C.cyan; ctx.lineWidth = 10; rr(370, 450, 500, 760, 36); ctx.stroke();
    latin('MRI', 620, 525, 70, C.cyan, 'center', 900);
    ctx.strokeStyle = 'rgba(255,255,255,0.5)'; ctx.lineWidth = 5;
    for (let i = 0; i < 4; i++) { ctx.beginPath(); ctx.arc(620, 835, 120 + i * 62, 0, 7); ctx.stroke(); }
  }
  if (v.kind === 'danger') warningSign(855, 500, 1, p);
  if (v.label) labelPill(v.label, 620, 1335, 620, 1180, p, false);
  hero(180, 830, 0.78, {
    t, emotion: scene.emotion, arm: idx === 0 ? 'point' : (scene.emotion === 'pain' ? 'pain' : 'wave'),
    look: [1, 0], talking: mouthFor(scene, t, ['patient', 'narrator', 'playful', 'doctor']), // sole character voices the scene
  });
  captions(scene, t);
}
/* ================= STYLE 2: Deep Dive 3D (tunnel / zoom layers) ================= */
function styleDeepDive(scene, idx, p, t) {
  const v = scene.visual || {};
  const grad = ctx.createRadialGradient(540, 850, 80, 540, 850, 1050);
  grad.addColorStop(0, '#5E1220'); grad.addColorStop(0.55, '#3D0A16'); grad.addColorStop(1, '#1C050B');
  ctx.fillStyle = grad; ctx.fillRect(0, 0, W, H);
  // vessel tunnel: rings rushing toward camera
  for (let i = 9; i >= 0; i--) {
    const u = ((i / 10) + (t * 0.14) % 0.1) % 1;
    const r = 60 + Math.pow(u, 1.7) * 980;
    ctx.strokeStyle = `rgba(229,122,138,${0.12 + u * 0.5})`;
    ctx.lineWidth = 6 + u * 34;
    ctx.beginPath(); ctx.ellipse(540, 850, r, r * 1.22, 0, 0, 7); ctx.stroke();
  }
  // floating blood cells drifting past
  for (let i = 0; i < 26; i++) {
    const seed = i * 7.3;
    const u = (rnd(seed) + t * (0.05 + rnd(seed + 1) * 0.08)) % 1;
    const ang = rnd(seed + 2) * Math.PI * 2;
    const dist = 90 + Math.pow(u, 1.6) * 760;
    const cx = 540 + Math.cos(ang) * dist, cy = 850 + Math.sin(ang) * dist * 1.2;
    const r = 7 + u * 46;
    ell(cx, cy, r, r * 0.72, `rgba(214,40,57,${0.25 + u * 0.65})`, ang);
    ell(cx, cy, r * 0.45, r * 0.32, `rgba(255,170,170,${0.2 + u * 0.5})`, ang);
  }
  // glowing centre organ, zooming in over the scene
  const zoom = lerp(0.72, 1.02, eio(p));
  const glow = ctx.createRadialGradient(540, 850, 30, 540, 850, 430);
  glow.addColorStop(0, 'rgba(79,209,232,0.5)'); glow.addColorStop(1, 'rgba(79,209,232,0)');
  ctx.fillStyle = glow; ctx.fillRect(60, 370, 960, 960);
  if (v.kind === 'checklist') checklist(sceneItems(scene), 540, 620, p, true);
  else drawDiagram(scene, 540, 850, 1.12 * zoom, p, t, true);
  if (v.kind === 'danger') warningSign(880, 520, 1.05, p);
  if (v.label) labelPill(v.label, 540, 1335, 540, 1140, p, true);
  header(true); termCard(scene, p);
  captions(scene, t);
}
/* ================= STYLE 3: Stick Story ================= */
function stickPerson(x, groundY, h, o) {
  o = o || {};
  const bob = o.walk ? Math.abs(Math.sin(o.t * 9)) * 14 : Math.sin(o.t * 2.6) * 5;
  const hipY = groundY - h * 0.48 - bob, shY = groundY - h * 0.78 - bob;
  const headR = h * 0.17, headY = shY - headR * 0.95;
  if (o.glow) {
    const g = ctx.createRadialGradient(x, groundY - h * 0.55, 30, x, groundY - h * 0.55, h * 0.75);
    g.addColorStop(0, 'rgba(255,212,59,0.34)'); g.addColorStop(1, 'rgba(255,212,59,0)');
    ctx.fillStyle = g; ctx.fillRect(x - h * 0.8, groundY - h * 1.35, h * 1.6, h * 1.45);
  }
  ctx.strokeStyle = C.ink; ctx.lineCap = 'round';
  const step = o.walk ? Math.sin(o.t * 9) * h * 0.17 : h * 0.13;
  ctx.lineWidth = h * 0.045;
  ctx.beginPath(); ctx.moveTo(x, hipY); ctx.lineTo(x - step, groundY); ctx.stroke();
  ctx.beginPath(); ctx.moveTo(x, hipY); ctx.lineTo(x + step, groundY); ctx.stroke();
  ctx.lineWidth = h * 0.055;
  ctx.beginPath(); ctx.moveTo(x, hipY); ctx.lineTo(x + (o.lean || 0) * h * 0.1, shY); ctx.stroke();
  const sx = x + (o.lean || 0) * h * 0.1;
  const arm = o.arm || 'down';
  const poses = {
    down: [[sx - h * 0.24, shY + h * 0.3], [sx + h * 0.24, shY + h * 0.3]],
    point: [[sx - h * 0.22, shY + h * 0.3], [sx + h * 0.42, shY - h * 0.08]],
    wave: [[sx - h * 0.22, shY + h * 0.3], [sx + h * 0.34, shY - h * 0.34 + Math.sin(o.t * 9) * 16]],
    pain: [[sx - h * 0.1, hipY + h * 0.06], [sx + h * 0.24, shY + h * 0.3]],
    shrug: [[sx - h * 0.36, shY - h * 0.05], [sx + h * 0.36, shY - h * 0.05]],
    think: [[sx - h * 0.22, shY + h * 0.3], [sx + h * 0.14, headY + headR * 0.75]],
  };
  (poses[arm] || poses.down).forEach(([hx, hy]) => {
    ctx.lineWidth = h * 0.045;
    ctx.beginPath(); ctx.moveTo(sx, shY + h * 0.04);
    ctx.quadraticCurveTo((sx + hx) / 2, (shY + hy) / 2 + h * 0.05, hx, hy); ctx.stroke();
    circ(hx, hy, h * 0.035, C.ink);
  });
  // big white eyes do the acting
  circ(sx, headY, headR, C.ink);
  const lk = o.look || [0, 0], blink = (o.t % 3.4) > 3.28;
  [-1, 1].forEach(sd => {
    const ex = sx + sd * headR * 0.36, ey = headY - headR * 0.12;
    if (blink) line(ex - headR * 0.2, ey, ex + headR * 0.2, ey, '#fff', headR * 0.09);
    else {
      ell(ex, ey, headR * 0.27, headR * (o.emotion === 'scared' || o.emotion === 'shock' ? 0.4 : 0.33), '#fff');
      circ(ex + lk[0] * headR * 0.11, ey + lk[1] * headR * 0.1, headR * 0.12, C.ink);
    }
  });
  ctx.strokeStyle = '#fff'; ctx.lineWidth = headR * 0.1;
  const my = headY + headR * 0.48;
  const sap = typeof o.talking === 'number' ? o.talking : (o.talking ? 0.7 : 0);
  if (sap > 0.03) ell(sx, my, headR * 0.2, headR * (0.04 + 0.2 * sap), '#fff');
  else if (o.emotion === 'happy') { ctx.beginPath(); ctx.arc(sx, my - headR * 0.14, headR * 0.4, 0.15 * Math.PI, 0.85 * Math.PI); ctx.stroke(); }
  else if (o.emotion === 'sad' || o.emotion === 'worried' || o.emotion === 'pain') {
    ctx.beginPath(); ctx.arc(sx, my + headR * 0.42, headR * 0.36, 1.15 * Math.PI, 1.85 * Math.PI); ctx.stroke();
  } else line(sx - headR * 0.26, my, sx + headR * 0.26, my, '#fff', headR * 0.1);
  if (o.cap) { ctx.fillStyle = C.gold; rr(sx - headR * 1.05, headY - headR * 1.18, headR * 2.1, headR * 0.42, headR * 0.2); ctx.fill(); }
  return { headX: sx, headY, headR };
}
function styleStickStory(scene, idx, p, t) {
  const v = scene.visual || {};
  const night = v.night || scene.emotion === 'scared' || v.kind === 'night';
  ctx.fillStyle = night ? '#232B3D' : '#DCEBF2'; ctx.fillRect(0, 0, W, H);
  // room: window, picture, lamp, floor
  ctx.fillStyle = night ? '#151C2B' : '#B9D6E4'; rr(90, 430, 300, 380, 24); ctx.fill();
  ctx.strokeStyle = night ? C.cream : C.ink; ctx.lineWidth = 10; rr(90, 430, 300, 380, 24); ctx.stroke();
  line(240, 430, 240, 810, night ? C.cream : C.ink, 8);
  line(90, 620, 390, 620, night ? C.cream : C.ink, 8);
  if (night) { circ(315, 520, 38, C.cream); circ(298, 508, 34, '#151C2B'); }
  else { circ(315, 520, 42, C.gold2); }
  ctx.fillStyle = '#fff'; rr(700, 450, 270, 200, 18); ctx.fill();
  ctx.strokeStyle = C.gold; ctx.lineWidth = 9; rr(700, 450, 270, 200, 18); ctx.stroke();
  drawDiagram(scene, 835, 552, 0.40, p, t, false); // wall picture = scene diagram
  line(905, 830, 905, 1240, C.ink, 14);
  ctx.fillStyle = night ? C.gold2 : C.gold;
  ctx.beginPath(); ctx.moveTo(825, 830); ctx.lineTo(985, 830); ctx.lineTo(945, 700); ctx.lineTo(865, 700);
  ctx.closePath(); ctx.fill();
  if (night) {
    const g = ctx.createRadialGradient(905, 830, 20, 905, 900, 520);
    g.addColorStop(0, 'rgba(255,212,59,0.4)'); g.addColorStop(1, 'rgba(255,212,59,0)');
    ctx.fillStyle = g; ctx.fillRect(360, 360, 720, 1080);
  }
  ctx.fillStyle = night ? '#2E2438' : '#C8A87E'; ctx.fillRect(0, 1240, W, 220);
  ctx.fillStyle = 'rgba(0,0,0,0.14)'; ctx.fillRect(0, 1240, W, 14);
  // gold step card
  const stepA = eob(seg(p, 0, 0.2));
  ctx.save(); ctx.translate(540, 415); ctx.scale(Math.max(stepA, 0.001), Math.max(stepA, 0.001));
  ctx.fillStyle = C.gold; rr(-250, -52, 500, 104, 52); ctx.fill();
  ctx.strokeStyle = C.ink; ctx.lineWidth = 6; rr(-250, -52, 500, 104, 52); ctx.stroke();
  text(`خطوة ${idx + 1}`, 95, 0, 54, C.ink);
  circ(-150, 0, 40, C.maroon); latin(String(idx + 1), -150, 2, 52, '#fff', 'center', 900);
  ctx.restore();
  const two = v.kind === 'two' || speakingWho(scene) === 'doctor';
  const heroArm = scene.emotion === 'pain' ? 'pain'
    : v.kind === 'think' ? 'think' : v.kind === 'walk' ? 'down' : 'point';
  const head = stickPerson(two ? 360 : 470, 1265, 800, {
    t, emotion: scene.emotion, arm: heroArm, walk: v.kind === 'walk',
    glow: night, look: [two ? 1 : 0.4, 0], talking: two ? mouthFor(scene, t, ['patient', 'playful', 'narrator']) : mouthFor(scene, t, ['patient', 'playful', 'narrator', 'doctor']),
  });
  if (two) stickPerson(745, 1265, 800, {
    t: t + 1.3, emotion: 'determined', arm: 'point', glow: night, cap: true,
    look: [-1, 0], talking: mouthFor(scene, t, ['doctor']),
  });
  if (v.kind === 'think' || v.thought) {
    const a = eob(seg(p, 0.25, 0.55));
    ctx.save(); ctx.globalAlpha = clamp(a, 0, 1);
    circ(head.headX + 205, head.headY - 150, 34, '#fff');
    circ(head.headX + 262, head.headY - 215, 48, '#fff');
    ell(head.headX + 345, head.headY - 300, 128, 92, '#fff');
    ctx.strokeStyle = C.ink; ctx.lineWidth = 6;
    ctx.beginPath(); ctx.ellipse(head.headX + 345, head.headY - 300, 128, 92, 0, 0, 7); ctx.stroke();
    text(v.thought || '؟', head.headX + 345, head.headY - 300, 56, C.maroon);
    ctx.restore();
  }
  if (v.kind === 'danger') warningSign(150, 1010, 1, p);
  header(false); termCard(scene, p);
  captions(scene, t, { bar: 'rgba(26,26,30,0.94)' });
}
/* ================= STYLE 4: Tall Tale 3D (playful town / clinic) ================= */
function styleTallTale(scene, idx, p, t) {
  const v = scene.visual || {};
  const sky = ctx.createLinearGradient(0, 0, 0, 1300);
  sky.addColorStop(0, '#8FD8F2'); sky.addColorStop(1, '#E8F7E9');
  ctx.fillStyle = sky; ctx.fillRect(0, 0, W, H);
  circ(905, 330, 82, C.gold2);
  ctx.strokeStyle = 'rgba(255,212,59,0.7)'; ctx.lineWidth = 12; ctx.lineCap = 'round';
  for (let i = 0; i < 8; i++) {
    const a = i * Math.PI / 4 + t * 0.15;
    ctx.beginPath();
    ctx.moveTo(905 + Math.cos(a) * 108, 330 + Math.sin(a) * 108);
    ctx.lineTo(905 + Math.cos(a) * 142, 330 + Math.sin(a) * 142);
    ctx.stroke();
  }
  [[220, 420, 1], [640, 350, 0.75], [430, 520, 0.6]].forEach(([cx, cy, s], i) => {
    const drift = ((t * 22 * s + i * 260) % 1250) - 90;
    ell(drift, cy, 105 * s, 44 * s, 'rgba(255,255,255,0.95)');
    ell(drift - 62 * s, cy + 12 * s, 66 * s, 34 * s, 'rgba(255,255,255,0.95)');
    ell(drift + 66 * s, cy + 12 * s, 72 * s, 36 * s, 'rgba(255,255,255,0.95)');
  });
  // town: clinic centre, houses sides (flat shapes, chunky outlines = toy 3D feel)
  const building = (x, y, w, h, wall, roof) => {
    ctx.fillStyle = 'rgba(0,0,0,0.16)'; rr(x + 16, y + 16, w, h, 20); ctx.fill();
    ctx.fillStyle = wall; ctx.strokeStyle = C.ink; ctx.lineWidth = 9;
    rr(x, y, w, h, 20); ctx.fill(); ctx.stroke();
    ctx.fillStyle = roof; ctx.beginPath();
    ctx.moveTo(x - 26, y + 8); ctx.lineTo(x + w / 2, y - 105); ctx.lineTo(x + w + 26, y + 8);
    ctx.closePath(); ctx.fill(); ctx.stroke();
  };
  building(40, 760, 250, 470, '#F6C8A0', C.maroon2);
  building(790, 720, 255, 510, '#BFE3D0', C.teal);
  building(330, 660, 420, 570, '#FFF6E3', C.maroon);
  // clinic cross + sign
  circ(540, 640, 62, '#fff');
  ctx.strokeStyle = C.gold; ctx.lineWidth = 7; ctx.beginPath(); ctx.arc(540, 640, 62, 0, 7); ctx.stroke();
  ctx.fillStyle = C.red;
  rr(522, 598, 36, 84, 8); ctx.fill(); rr(498, 622, 84, 36, 8); ctx.fill();
  ctx.fillStyle = C.maroon; rr(385, 745, 310, 78, 20); ctx.fill();
  text('عيادة ميدبرو', 540, 786, 46, '#fff');
  // windows + door
  [[105, 860], [185, 860], [855, 830], [940, 830], [410, 900], [640, 900]].forEach(([x, y]) => {
    ctx.fillStyle = C.cyan; ctx.strokeStyle = C.ink; ctx.lineWidth = 7;
    rr(x - 38, y - 48, 76, 96, 14); ctx.fill(); ctx.stroke();
    line(x, y - 48, x, y + 48, C.ink, 5);
  });
  ctx.fillStyle = C.teal; ctx.strokeStyle = C.ink; ctx.lineWidth = 8;
  rr(478, 1010, 124, 220, 22); ctx.fill(); ctx.stroke();
  circ(578, 1125, 11, C.gold2);
  // road + grass
  ctx.fillStyle = '#7FC96B'; ctx.fillRect(0, 1230, W, 230);
  ctx.fillStyle = '#9AA3AD'; ctx.beginPath();
  ctx.moveTo(430, 1230); ctx.lineTo(650, 1230); ctx.lineTo(790, 1460); ctx.lineTo(290, 1460);
  ctx.closePath(); ctx.fill();
  ctx.strokeStyle = '#fff'; ctx.lineWidth = 10; ctx.setLineDash([36, 30]);
  ctx.beginPath(); ctx.moveTo(540, 1245); ctx.lineTo(540, 1455); ctx.stroke(); ctx.setLineDash([]);
  ctx.fillStyle = 'rgba(255,255,255,0.94)'; ctx.strokeStyle = C.gold; ctx.lineWidth = 7;
  rr(310, 330, 460, 330, 36); ctx.fill(); ctx.stroke();
  drawDiagram(scene, 540, 495, 0.74, p, t, false);
  const bounce = Math.abs(Math.sin(t * 4.4)) * 16;
  hero(300, 1010 - bounce, 0.72, {
    t, emotion: scene.emotion, hat: C.gold, shirt: C.maroon2,
    arm: v.kind === 'walk' ? 'down' : 'wave', walk: v.kind === 'walk',
    talking: mouthFor(scene, t, ['patient', 'playful', 'narrator']), look: [0.6, 0],
  });
  doctor(800, 1045, 0.72, {
    t, emotion: 'happy', arm: speakingWho(scene) === 'doctor' ? 'point' : 'wave',
    talking: mouthFor(scene, t, ['doctor']), look: [-0.7, 0],
  });
  if (v.label) labelPill(v.label, 540, 470, 540, 600, p, false);
  if (v.kind === 'danger') warningSign(150, 560, 1, p);
  header(false); termCard(scene, p);
  captions(scene, t);
}

/* ================= STYLE 5: Night File 3D (dark case-file) ================= */
function styleNightFile(scene, idx, p, t) {
  const v = scene.visual || {};
  ctx.fillStyle = '#0A0A10'; ctx.fillRect(0, 0, W, H);
  // one light: lamp cone from top-left
  const cone = ctx.createLinearGradient(150, 240, 640, 1250);
  cone.addColorStop(0, 'rgba(255,224,150,0.34)'); cone.addColorStop(1, 'rgba(255,224,150,0.02)');
  ctx.fillStyle = cone; ctx.beginPath();
  ctx.moveTo(120, 250); ctx.lineTo(230, 250); ctx.lineTo(920, 1300); ctx.lineTo(240, 1300);
  ctx.closePath(); ctx.fill();
  line(175, 200, 175, 255, C.cream, 10);
  ctx.fillStyle = '#2A2A33'; ctx.beginPath();
  ctx.moveTo(95, 330); ctx.lineTo(255, 330); ctx.lineTo(215, 245); ctx.lineTo(135, 245);
  ctx.closePath(); ctx.fill();
  circ(175, 338, 26, C.gold2);
  // faceless subject silhouette, red rim (red = the subject)
  ctx.save(); ctx.translate(300, 1010);
  ctx.fillStyle = '#17171F';
  ctx.beginPath(); ctx.arc(0, -265, 105, 0, 7); ctx.fill();
  rr(-125, -165, 250, 400, 85); ctx.fill();
  ctx.strokeStyle = C.red; ctx.lineWidth = 9;
  ctx.beginPath(); ctx.arc(0, -265, 105, -0.5, 1.5); ctx.stroke();
  ctx.beginPath(); ctx.moveTo(112, -120); ctx.quadraticCurveTo(135, 60, 118, 225); ctx.stroke();
  ctx.restore();
  // case file folder with evidence photo + red string
  ctx.save(); ctx.translate(685, 855); ctx.rotate(-0.035);
  ctx.fillStyle = 'rgba(0,0,0,0.55)'; rr(-268, -318, 540, 690, 26); ctx.fill();
  ctx.fillStyle = '#D9BE8C'; rr(-280, -330, 540, 690, 26); ctx.fill();
  ctx.fillStyle = '#C8A96F'; rr(-280, -330, 250, 66, 26); ctx.fill();
  ctx.fillStyle = C.paper; rr(-238, -238, 456, 560, 14); ctx.fill();
  text(v.fileLabel || 'ملف الحالة', 0, -292, 50, C.ink);
  // evidence polaroid with organ sketch
  ctx.save(); ctx.translate(-95, -55); ctx.rotate(-0.06);
  ctx.fillStyle = '#fff'; rr(-125, -150, 250, 320, 10); ctx.fill();
  ctx.fillStyle = '#102A33'; rr(-105, -130, 210, 225, 8); ctx.fill();
  drawDiagram(scene, 0, -12, 0.36, p, t, true);
  text(scene.termAr || 'الدليل', 0, 132, 36, C.ink);
  ctx.restore();
  // redacted lines
  for (let i = 0; i < 5; i++) {
    ctx.fillStyle = i % 2 ? '#3A3A44' : '#55555F';
    rr(-30 + (i % 2) * 26, -168 + i * 58, 225 - (i % 3) * 42, 30, 8); ctx.fill();
  }
  // red circle drawn on, around the key line
  const circP = eo(seg(p, 0.3, 0.75));
  if (circP > 0) {
    ctx.strokeStyle = C.red; ctx.lineWidth = 10; ctx.lineCap = 'round';
    ctx.beginPath();
    ctx.ellipse(82, 78, 158, 62, -0.04, -0.4, -0.4 + Math.PI * 2 * circP);
    ctx.stroke();
  }
  text(scene.termAr || '', 0, 268, 46, C.maroon);
  // stamp slams in late in the scene
  const stampA = seg(p, 0.62, 0.8);
  if (stampA > 0) {
    ctx.save(); ctx.translate(95, 185); ctx.rotate(-0.24);
    const sc = lerp(2.1, 1, eo(stampA));
    ctx.scale(sc, sc); ctx.globalAlpha = clamp(stampA * 1.6, 0, 0.92);
    ctx.strokeStyle = C.red; ctx.lineWidth = 8; rr(-175, -52, 350, 104, 16); ctx.stroke();
    text(v.stamp || 'ملف مفتوح', 0, 0, 58, C.red);
    ctx.restore();
  }
  ctx.restore();
  // red string from subject to file
  ctx.strokeStyle = 'rgba(214,40,57,0.85)'; ctx.lineWidth = 6; ctx.setLineDash([14, 10]);
  ctx.beginPath(); ctx.moveTo(405, 790);
  ctx.quadraticCurveTo(480, 700 + Math.sin(t * 2) * 8, 470, 640); ctx.stroke();
  ctx.setLineDash([]);
  circ(405, 790, 13, C.red); circ(470, 640, 13, C.red);
  // typewriter date stamp, typed on
  const stampText = v.dateStamp || (scene.termEn || 'CASE FILE');
  const typed = stampText.slice(0, Math.floor(stampText.length * seg(p, 0, 0.5)));
  ctx.font = '700 40px "Courier New",monospace'; ctx.direction = 'ltr';
  ctx.textAlign = 'left'; ctx.textBaseline = 'middle'; ctx.fillStyle = C.cream;
  ctx.fillText(typed, 70, 432);
  latin(`FILE ${String(idx + 1).padStart(2, '0')}`, 70, 488, 34, 'rgba(243,234,211,0.6)', 'left', 700);
  // film grain (deterministic)
  ctx.fillStyle = 'rgba(255,255,255,0.16)';
  for (let i = 0; i < 130; i++) {
    const gx = rnd(i * 3.1 + Math.floor(t * 24) * 0.37) * W;
    const gy = rnd(i * 5.7 + Math.floor(t * 24) * 0.91) * H;
    ctx.fillRect(gx, gy, 2.4, 2.4);
  }
  const vig = ctx.createRadialGradient(540, 900, 420, 540, 900, 1150);
  vig.addColorStop(0, 'rgba(0,0,0,0)'); vig.addColorStop(1, 'rgba(0,0,0,0.55)');
  ctx.fillStyle = vig; ctx.fillRect(0, 0, W, H);
  header(true); termCard(scene, p);
  captions(scene, t, { bar: 'rgba(13,13,18,0.94)' });
}
/* ================= STYLE 6: Paper Atlas (cut-paper map) ================= */
function cutShape(pathFn, fill) {
  ctx.save(); ctx.translate(9, 13);
  ctx.fillStyle = 'rgba(90,60,20,0.28)'; pathFn(); ctx.fill(); ctx.restore();
  ctx.fillStyle = fill; pathFn(); ctx.fill();
  ctx.strokeStyle = 'rgba(255,252,240,0.95)'; ctx.lineWidth = 5; pathFn(); ctx.stroke();
}
function stylePaperAtlas(scene, idx, p, t) {
  const v = scene.visual || {};
  ctx.fillStyle = C.parchment; ctx.fillRect(0, 0, W, H);
  // parchment fibres / age spots
  for (let i = 0; i < 90; i++) {
    ell(rnd(i * 1.7) * W, rnd(i * 2.9) * H, 14 + rnd(i) * 46, 8 + rnd(i + 4) * 22,
      `rgba(160,120,60,${0.05 + rnd(i + 8) * 0.07})`, rnd(i + 2) * 3);
  }
  ctx.strokeStyle = 'rgba(110,20,35,0.5)'; ctx.lineWidth = 5;
  rr(38, 228, W - 76, 1180, 26); ctx.stroke();
  // sea
  cutShape(() => { rr(70, 470, 940, 780, 60); }, '#B9D9DE');
  // landmass (invented coastline, body-as-country)
  const land = () => {
    ctx.beginPath();
    ctx.moveTo(215, 620);
    ctx.bezierCurveTo(300, 500, 520, 505, 640, 575);
    ctx.bezierCurveTo(820, 600, 905, 730, 845, 880);
    ctx.bezierCurveTo(800, 1050, 620, 1160, 455, 1125);
    ctx.bezierCurveTo(285, 1095, 165, 950, 190, 790);
    ctx.bezierCurveTo(198, 715, 195, 665, 215, 620);
    ctx.closePath();
  };
  cutShape(land, '#E4C98F');
  // organ as the capital city
  const ox = 545, oy = 845;
  circ(ox, oy, 118, 'rgba(255,252,240,0.85)');
  drawDiagram(scene, ox, oy, 0.54, p, t, false);
  // crimson dashed route travelling to the capital
  const route = [[235, 1115], [330, 975], [415, 1010], [470, 905], [ox - 60, oy + 40]];
  ctx.strokeStyle = C.maroon2; ctx.lineWidth = 11; ctx.lineCap = 'round';
  ctx.setLineDash([26, 20]); ctx.lineDashOffset = -t * 60;
  ctx.beginPath(); ctx.moveTo(route[0][0], route[0][1]);
  route.slice(1).forEach(([x, y]) => ctx.lineTo(x, y)); ctx.stroke();
  ctx.setLineDash([]);
  route.forEach(([x, y], i) => {
    circ(x, y, i === route.length - 1 ? 17 : 13, C.paper);
    ctx.strokeStyle = C.maroon2; ctx.lineWidth = 6;
    ctx.beginPath(); ctx.arc(x, y, i === route.length - 1 ? 17 : 13, 0, 7); ctx.stroke();
  });
  // traveller figure walking the route
  const u = eio(seg(p, 0, 0.9)) * (route.length - 1);
  const ri = Math.min(Math.floor(u), route.length - 2), rf = u - ri;
  const px = lerp(route[ri][0], route[ri + 1][0], rf);
  const py = lerp(route[ri][1], route[ri + 1][1], rf);
  ctx.save(); ctx.translate(px, py - 58 + Math.abs(Math.sin(t * 8)) * -7);
  cutShape(() => { ctx.beginPath(); ctx.arc(0, -52, 34, 0, 7); }, C.skin);
  cutShape(() => { rr(-30, -22, 60, 92, 20); }, C.teal);
  ctx.fillStyle = C.maroon; rr(-48, -88, 96, 20, 10); ctx.fill();
  rr(-30, -122, 60, 40, 12); ctx.fill();
  ctx.restore();
  // compass
  ctx.save(); ctx.translate(905, 565);
  circ(0, 0, 72, 'rgba(251,246,233,0.92)');
  ctx.strokeStyle = C.maroon; ctx.lineWidth = 5; ctx.beginPath(); ctx.arc(0, 0, 72, 0, 7); ctx.stroke();
  for (let i = 0; i < 4; i++) {
    ctx.save(); ctx.rotate(i * Math.PI / 2 + Math.sin(t * 0.8) * 0.06);
    ctx.fillStyle = i === 0 ? C.red : C.maroon;
    ctx.beginPath(); ctx.moveTo(0, -62); ctx.lineTo(15, 0); ctx.lineTo(-15, 0);
    ctx.closePath(); ctx.fill(); ctx.restore();
  }
  latin('N', 0, -92, 36, C.maroon, 'center', 900);
  ctx.restore();
  // gold ribbon with era / term
  const ribA = eob(seg(p, 0, 0.25));
  ctx.save(); ctx.translate(540, 425); ctx.scale(Math.max(ribA, 0.001), Math.max(ribA, 0.001));
  ctx.fillStyle = C.gold;
  ctx.beginPath();
  ctx.moveTo(-330, -48); ctx.lineTo(330, -48); ctx.lineTo(300, 0); ctx.lineTo(330, 48);
  ctx.lineTo(-330, 48); ctx.lineTo(-300, 0); ctx.closePath(); ctx.fill();
  ctx.strokeStyle = 'rgba(90,60,20,0.6)'; ctx.lineWidth = 5; ctx.stroke();
  text(v.ribbon || scene.termAr || 'الخريطة', 0, 2, 52, C.ink);
  ctx.restore();
  // wax seal
  ctx.save(); ctx.translate(170, 1310); ctx.rotate(-0.2);
  circ(0, 0, 62, C.maroon2);
  ctx.strokeStyle = C.gold; ctx.lineWidth = 5; ctx.beginPath(); ctx.arc(0, 0, 46, 0, 7); ctx.stroke();
  latin('MP', 0, 2, 44, C.gold2, 'center', 900);
  ctx.restore();
  if (v.label) labelPill(v.label, 700, 1295, ox + 80, oy + 90, p, false);
  header(false); termCard(scene, p);
  captions(scene, t, { bar: 'rgba(110,20,35,0.96)' });
}
/* ================= STYLE 7: Presenter (دكتور ميدبرو + board) ================= */
function stylePresenter(scene, idx, p, t) {
  const v = scene.visual || {};
  ctx.fillStyle = C.bg; ctx.fillRect(0, 0, W, H);
  ctx.fillStyle = 'rgba(201,162,39,0.14)';
  for (let i = 0; i < 6; i++) { ctx.beginPath(); ctx.arc(120 + i * 185, 1330, 62, 0, 7); ctx.fill(); }
  // drawing board: right two-thirds
  ctx.fillStyle = 'rgba(0,0,0,0.16)'; rr(408, 428, 622, 880, 40); ctx.fill();
  ctx.fillStyle = '#fff'; rr(392, 412, 622, 880, 40); ctx.fill();
  ctx.strokeStyle = C.maroon; ctx.lineWidth = 9; rr(392, 412, 622, 880, 40); ctx.stroke();
  ctx.fillStyle = C.gold; rr(392, 412, 622, 26, 13); ctx.fill();
  if (v.kind === 'checklist') {
    checklist(sceneItems(scene), 703, 620, p, false);
  } else if (v.kind === 'claim') {
    // kinetic claim: words land one by one with the voice
    const { words } = wrapWords(v.claim || scene.display, 520, 84);
    const active = activeWord(scene, t, words.length);
    words.slice(0, 8).forEach((w, i) => {
      const a = eob(seg(p, i * 0.09, i * 0.09 + 0.18));
      if (a <= 0) return;
      ctx.save();
      ctx.translate(703, 560 + i * 112); ctx.scale(Math.max(a, 0.001), Math.max(a, 0.001));
      text(w, 0, 0, 84, i === active ? C.gold : C.maroon);
      ctx.restore();
    });
  } else {
    // organ sketch draws on, then fills
    const drawP = seg(p, 0.05, 0.55);
    ctx.save();
    ctx.beginPath(); ctx.rect(392, 412, 622 * drawP, 880); ctx.clip();
    drawDiagram(scene, 703, 845, 1.18, p, t, false); // board diagram matches narration
    ctx.restore();
    if (v.label) labelPill(v.label, 703, 1215, 703, 1080, p, false);
    if (v.kind === 'danger') warningSign(925, 540, 0.95, p);
  }
  // presenter: left third, pointing at the board, glancing at it
  const glance = seg(p, 0.1, 0.3) < 1 ? [1, 0] : [0, 0];
  doctor(205, 880, 1.28, {
    t, emotion: scene.emotion === 'neutral' ? 'happy' : scene.emotion,
    arm: 'point', talking: mouthFor(scene, t, ['doctor', 'narrator', 'playful', 'patient']), look: glance, // sole presenter voices scene
  });
  ctx.fillStyle = C.maroon; rr(48, 1300, 320, 84, 42); ctx.fill();
  header(false); termCard(scene, p);
  captions(scene, t);
}
/* ================= STYLE 8: Drama (cartoon close-ups, big captions) ================= */
function dramaFace(x, y, r, o) {
  // hair mass behind face
  if (o.female) {
    ell(x, y + r * 0.12, r * 1.14, r * 1.3, o.hair || '#3A2418');
    ell(x - r * 0.95, y + r * 0.75, r * 0.34, r * 0.85, o.hair || '#3A2418');
    ell(x + r * 0.95, y + r * 0.75, r * 0.34, r * 0.85, o.hair || '#3A2418');
  }
  circ(x, y, r, o.skin || C.skin);
  ctx.strokeStyle = C.ink; ctx.lineWidth = r * 0.045;
  ctx.beginPath(); ctx.arc(x, y, r, 0, 7); ctx.stroke();
  if (o.female) {
    ctx.fillStyle = o.hair || '#3A2418';
    ctx.beginPath(); ctx.arc(x, y - r * 0.34, r * 0.98, Math.PI * 1.02, Math.PI * 1.98);
    ctx.quadraticCurveTo(x, y - r * 0.52, x - r * 0.98, y - r * 0.34);
    ctx.closePath(); ctx.fill();
  } else {
    ctx.fillStyle = o.hair || C.ink;
    ctx.beginPath(); ctx.arc(x, y - r * 0.42, r * 0.96, Math.PI, 0); ctx.fill();
  }
  face(x, y + r * 0.08, r * 0.92, o.emotion, o.t, o.talking, o.look);
  if (o.tear) {
    // tear held at the eye, then falls — the emotional beat
    const fall = eo(seg(o.p, 0.45, 0.85));
    const ty = y + r * 0.02 + fall * r * 1.15;
    const tx = x - r * 0.34;
    ctx.save(); ctx.globalAlpha = 0.95 - fall * 0.25;
    ctx.fillStyle = '#7FD4F2';
    ctx.beginPath();
    ctx.moveTo(tx, ty - r * 0.16);
    ctx.quadraticCurveTo(tx + r * 0.13, ty + r * 0.05, tx, ty + r * 0.16);
    ctx.quadraticCurveTo(tx - r * 0.13, ty + r * 0.05, tx, ty - r * 0.16);
    ctx.fill(); ctx.restore();
    ell(x - r * 0.34, y - r * 0.02, r * 0.2, r * 0.07, 'rgba(127,212,242,0.55)');
  }
}
function styleDrama(scene, idx, p, t) {
  const v = scene.visual || {};
  const clinic = v.location !== 'home';
  const bgGrad = ctx.createLinearGradient(0, 0, 0, H);
  if (clinic) { bgGrad.addColorStop(0, '#DCEFEA'); bgGrad.addColorStop(1, '#F7F1E5'); }
  else { bgGrad.addColorStop(0, '#F3DFC8'); bgGrad.addColorStop(1, '#EFD9E4'); }
  ctx.fillStyle = bgGrad; ctx.fillRect(0, 0, W, H);
  // soft set: window light + poster / picture
  ctx.fillStyle = 'rgba(255,255,255,0.55)'; rr(60, 420, 330, 520, 30); ctx.fill();
  ctx.strokeStyle = 'rgba(110,20,35,0.35)'; ctx.lineWidth = 8; rr(60, 420, 330, 520, 30); ctx.stroke();
  line(225, 420, 225, 940, 'rgba(110,20,35,0.3)', 7);
  ctx.fillStyle = '#fff'; rr(735, 445, 280, 360, 24); ctx.fill();
  ctx.strokeStyle = C.gold; ctx.lineWidth = 8; rr(735, 445, 280, 360, 24); ctx.stroke();
  drawDiagram(scene, 875, 625, 0.56, p, t, false); // poster = scene diagram
  // location caption (setup beat)
  if (v.locationLabel) {
    const a = eob(seg(p, 0, 0.2));
    ctx.save(); ctx.globalAlpha = clamp(a, 0, 1);
    ctx.fillStyle = 'rgba(26,26,30,0.85)'; rr(300, 372, 480, 76, 38); ctx.fill();
    text(v.locationLabel, 540, 412, 42, '#fff');
    ctx.restore();
  }
  const patientSpeaking = mouthFor(scene, t, ['patient', 'playful']);
  const push = lerp(0.94, 1.05, eio(p)); // slow push-in on the emotion
  // patient close-up (left, larger) + doctor (right, calm)
  ctx.save(); ctx.translate(360, 1010); ctx.scale(push, push); ctx.translate(-360, -1010);
  ctx.fillStyle = v.patientShirt || C.pink;
  rr(360 - 235, 1245, 470, 260, 90); ctx.fill();
  ctx.strokeStyle = C.ink; ctx.lineWidth = 8; rr(360 - 235, 1245, 470, 260, 90); ctx.stroke();
  dramaFace(360, 1010, 245, {
    female: !/أبو|الشاب|كريم|patient-m/.test(JSON.stringify(DATA.scenes.map(x=>x.speaker||x.role||''))), emotion: scene.emotion, t, p,
    talking: patientSpeaking, tear: v.tear || scene.emotion === 'sad',
    look: [0.8, 0.1],
  });
  ctx.restore();
  doctor(820, 1085, 0.92, {
    t, emotion: 'determined', arm: speakingWho(scene) === 'doctor' ? 'point' : 'down',
    talking: mouthFor(scene, t, ['doctor', 'narrator']), look: [-0.8, 0.1],
  });
  // name tags
  ctx.fillStyle = 'rgba(110,20,35,0.94)'; rr(215, 1332, 290, 72, 36); ctx.fill();
  const _pn=(DATA.scenes.find(x=>/أبو|أم|الشاب|كريم/.test(x.speaker||''))||{}).speaker||'المريض'; text(_pn, 360, 1370, 42, '#fff');
  ctx.fillStyle = 'rgba(14,124,123,0.94)'; rr(688, 1332, 264, 72, 36); ctx.fill();
  if (v.kind === 'danger') warningSign(120, 1080, 0.95, p);
  header(false); termCard(scene, p);
  captions(scene, t, { big: true });
}

/* ================= dispatcher ================= */
const STYLES = {
  'inside-out': styleInsideOut,
  'deep-dive': styleDeepDive,
  'stick-story': styleStickStory,
  'tall-tale': styleTallTale,
  'night-file': styleNightFile,
  'paper-atlas': stylePaperAtlas,
  'presenter': stylePresenter,
  'drama': styleDrama,
};
window.STYLES = Object.keys(STYLES);
window.draw = function (t) {
  const dur = DATA ? DATA.duration : 36;
  let scene = null, idx = 0;
  if (DATA && DATA.scenes && DATA.scenes.length) {
    idx = 0; // active scene = last scene whose start <= t (exact voice sync;
    // previous scene holds through the silent gap, first scene during lead)
    for (let i = 0; i < DATA.scenes.length; i++) if (t >= DATA.scenes[i].start) idx = i;
    scene = DATA.scenes[idx];
  }
  const p = scene ? clamp((t - scene.start) / Math.max(scene.end - scene.start, 0.1), 0, 1) : 0;
  const style = (DATA && STYLES[DATA.style]) ? DATA.style : 'inside-out';
  if (scene) STYLES[style](scene, idx, p, t);
  else { ctx.fillStyle = C.bg; ctx.fillRect(0, 0, W, H); header(false); }
  progress(t, dur, style === 'night-file' || style === 'deep-dive');
  endCard(t, dur);
};
window.draw(0);
