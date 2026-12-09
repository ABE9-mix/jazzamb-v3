# -*- coding: utf-8 -*-
"""介绍页：hero 换图标 + 音频粒子背景；试听区改成 Web Audio 实时渲染 demo。"""
import re
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

# ---------------------------------------------------------------- 1. CSS
css = """
  /* ===================== Hero 图标 + 音频粒子背景 ===================== */
  .hero{position:relative;overflow:hidden}
  .hero-fx{position:absolute;inset:0;width:100%;height:100%;z-index:0;pointer-events:none}
  .hero .wrap{position:relative;z-index:1}
  .hero-icon{margin:0;display:flex;flex-direction:column;align-items:center;gap:22px}
  .icon-tile{
    width:min(340px,100%);aspect-ratio:1;border-radius:24%;
    background:linear-gradient(155deg,var(--accent-soft),transparent 72%);
    display:grid;place-items:center;
    box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--accent) 14%,transparent);
    animation:icon-breathe 7s ease-in-out infinite;
  }
  .icon-tile svg{width:66%;height:66%;display:block}
  @keyframes icon-breathe{0%,100%{transform:scale(1)}50%{transform:scale(1.035)}}

  /* ===================== 实时渲染试听 ===================== */
  .live{background:var(--surface);border-radius:var(--radius);padding:44px 40px}
  .live-stage{height:230px;position:relative}
  #liveSpectrum{width:100%;height:100%;display:block}
  .live-bar{display:flex;align-items:center;gap:18px;margin-top:26px}
  .live-play{
    width:56px;height:56px;border-radius:50%;border:0;flex:none;cursor:pointer;
    background:var(--accent);color:var(--mark-fg);display:grid;place-items:center;
    transition:transform .12s ease,filter .15s ease;
  }
  .live-play:hover{filter:brightness(1.08)}
  .live-play:active{transform:scale(.96)}
  .live-play svg{width:22px;height:22px}
  .live-track{flex:1;height:6px;border-radius:3px;background:var(--surface-3);position:relative;cursor:pointer}
  .live-track i{position:absolute;left:0;top:0;bottom:0;width:0;background:var(--accent);border-radius:3px}
  .live-time{font-size:13px;color:var(--dim);font-variant-numeric:tabular-nums;white-space:nowrap}
  .live-chips{display:flex;gap:10px;margin-top:22px;flex-wrap:wrap}
  .live-chip{
    height:44px;padding:0 18px;border-radius:999px;border:0;cursor:pointer;
    background:var(--surface-2);color:var(--muted);font-size:14px;font-family:inherit;
    transition:background .15s ease,color .15s ease,transform .12s ease;
  }
  .live-chip:hover{color:var(--text)}
  .live-chip:active{transform:scale(.97)}
  .live-chip[aria-checked="true"]{background:var(--accent);color:var(--mark-fg);font-weight:500}
  .live-now{margin-top:16px;font-size:14px;color:var(--muted);line-height:1.8}
  .live-note{margin-top:26px;font-size:14px;color:var(--dim);line-height:1.95;max-width:44em}
  @media(max-width:680px){
    .live{padding:28px 22px}
    .live-stage{height:170px}
    .icon-tile{width:min(260px,100%)}
  }
"""
anchor = "</style>"
i = s.find(anchor)
assert i != -1
s = s[:i] + css + "\n" + s[i:]

# ---------------------------------------------------------------- 2. Hero markup
old_fig = """      <figure>
        <div class="device"><img src="assets/img/player-home.webp" alt="Juke 播放器主界面：频谱地平线与当前风格" loading="eager"></div>
        <div class="device-cap"><span>Juke Desktop · 1280×800</span><span>实时频谱地平线</span></div>
      </figure>"""
new_fig = """      <figure class="hero-icon">
        <div class="icon-tile" aria-hidden="true">
          <svg viewBox="0 0 24 24" role="img" aria-label="Juke 图标：一支萨克斯">
            <circle cx="12" cy="12" r="11" fill="var(--accent)" fill-opacity="0.14"/>
            <g fill="var(--accent)" fill-opacity="0.45">
              <path d="M2.9 4.5 6.1 3.5v1.9L2.9 4.5Z"/>
              <rect x="8.3" y="8.5" width="2.4" height="0.9" rx="0.45"/>
              <rect x="8.3" y="11.4" width="2.4" height="0.9" rx="0.45"/>
              <rect x="8.3" y="14.3" width="2.4" height="0.9" rx="0.45"/>
              <circle cx="7.7" cy="8.95" r="1.05"/>
              <circle cx="7.7" cy="11.85" r="1.05"/>
              <circle cx="7.7" cy="14.75" r="1.05"/>
            </g>
            <path d="M6.4 4.3h1.2c2.3 0 3.7 1.5 3.7 3.6v8c0 2.3 1.7 3.9 3.8 3.9s3.8-1.6 3.8-3.9v-2.1"
                  fill="none" stroke="var(--accent)" stroke-width="2.2"
                  stroke-linecap="round" stroke-linejoin="round"/>
            <path d="M19.1 13.6 15.9 9.2h6.9l-3.7 4.4Z" fill="var(--accent)"/>
          </svg>
        </div>
        <div class="device-cap"><span>Juke · Material 两色图标</span><span>萨克斯 / 爵士</span></div>
      </figure>"""
assert old_fig in s, "hero figure"
s = s.replace(old_fig, new_fig, 1)

old_hero = '  <section class="hero" style="border-top:0">'
new_hero = ('  <section class="hero" style="border-top:0">\n'
            '    <canvas class="hero-fx" id="heroFx" aria-hidden="true"></canvas>')
assert old_hero in s
s = s.replace(old_hero, new_hero, 1)

# ---------------------------------------------------------------- 3. listen 区块
i = s.find('  <section id="listen">')
j = s.find('  <!-- ================= IDEA ================= -->')
assert i != -1 and j > i, "listen block"

live = '''    <section id="listen">
      <div class="wrap">
        <div class="sec-head">
          <div>
            <div class="eyebrow">Listen first</div>
            <h2>体验即时即兴音乐</h2>
          </div>
          <p>下面三段不是采样素材，也不是循环拼接，而是项目里完整的 Transformer 引擎逐小节生成、FluidSynth 渲染的原始结果。播放时频谱由本页实时绘制。</p>
        </div>

        <div class="live">
          <div class="live-stage"><canvas id="liveSpectrum" aria-label="实时频谱地平线"></canvas></div>
          <div class="live-bar">
            <button class="live-play" id="livePlay" type="button" aria-label="播放">
              <svg viewBox="0 0 24 24" fill="currentColor"><path d="M8 5v14l11-7z"/></svg>
            </button>
            <div class="live-track" id="liveTrack"><i id="liveFill"></i></div>
            <span class="live-time" id="liveTime">00:00 / 00:00</span>
          </div>
          <div class="live-chips" id="liveChips" role="radiogroup" aria-label="试听曲目">
            <button class="live-chip" type="button" role="radio" aria-checked="true"
                    data-src="assets/audio/demo-jp-club.mp3"
                    data-name="日系俱乐部爵士"
                    data-meta="Modern JP Club Jazz · 108 BPM · 32 小节">日系俱乐部爵士</button>
            <button class="live-chip" type="button" role="radio" aria-checked="false"
                    data-src="assets/audio/demo-us-swing.mp3"
                    data-name="美式摇摆"
                    data-meta="Traditional US Swing · 132 BPM · 32 小节">美式摇摆</button>
            <button class="live-chip" type="button" role="radio" aria-checked="false"
                    data-src="assets/audio/demo-peak.mp3"
                    data-name="高潮段 · B"
                    data-meta="Peak Section · 全声部进入 · 18 小节">高潮段 · B</button>
          </div>
          <div class="live-now" id="liveNow">选择曲目后点击播放</div>
          <p class="live-note">
            以上三段为完整引擎（Transformer）逐小节生成；体验版 EXE 的实时演奏默认走轻量规则引擎，启动约 2 秒。
            需要实时 Transformer 生成，请下载完整版（含 446 MB 权重）。
          </p>
        </div>
      </div>
    </section>

'''
s = s[:i] + live + s[j:]

# ---------------------------------------------------------------- 4. JS
old_js_start = s.find("/* ---------- 试听：自定义播放器 ---------- */")
old_js_end = s.find("</script>", old_js_start)
assert old_js_start != -1 and old_js_end > old_js_start, "demo js"

new_js = r'''/* ---------- 主题色缓存 ---------- */
const themeCache = { accent: '232,163,61', dim: '124,138,156', value: '' };
function refreshTheme() {
  const cs = getComputedStyle(document.documentElement);
  const raw = cs.getPropertyValue('--accent').trim();
  if (raw && raw !== themeCache.value) {
    themeCache.value = raw;
    let h = raw.replace('#', '');
    if (h.length === 3) h = h.split('').map((c) => c + c).join('');
    const n = parseInt(h, 16);
    if (!Number.isNaN(n)) themeCache.accent = [(n >> 16) & 255, (n >> 8) & 255, n & 255].join(',');
  }
}
new MutationObserver(refreshTheme).observe(document.documentElement,
  { attributes: true, attributeFilter: ['data-theme'] });
refreshTheme();

/* ---------- 共享音频分析（Web Audio） ---------- */
const audio = new Audio();
audio.preload = 'none';
let actx = null, analyser = null, bins = null;
function ensureAudio() {
  if (actx) return;
  const AC = window.AudioContext || window.webkitAudioContext;
  if (!AC) return;
  actx = new AC();
  analyser = actx.createAnalyser();
  analyser.fftSize = 256;
  analyser.smoothingTimeConstant = 0.8;
  bins = new Uint8Array(analyser.frequencyBinCount);
  try {
    actx.createMediaElementSource(audio).connect(analyser);
    analyser.connect(actx.destination);
  } catch (e) { analyser = null; }
}
function readBands(count) {
  const out = new Array(count).fill(0);
  if (!analyser) return out;
  analyser.getByteFrequencyData(bins);
  const step = Math.max(1, Math.floor(bins.length * 0.72 / count));
  for (let i = 0; i < count; i++) {
    let peak = 0;
    for (let k = 0; k < step; k++) {
      const v = bins[Math.min(bins.length - 1, i * step + k)] || 0;
      if (v > peak) peak = v;
    }
    out[i] = peak / 255;
  }
  return out;
}
function audioLevel(bands) {
  let sum = 0;
  for (let i = 0; i < bands.length; i++) sum += bands[i];
  return bands.length ? sum / bands.length : 0;
}

/* ---------- 播放器控件 ---------- */
const livePlay = document.getElementById('livePlay');
const liveFill = document.getElementById('liveFill');
const liveTime = document.getElementById('liveTime');
const liveTrack = document.getElementById('liveTrack');
const liveNow = document.getElementById('liveNow');
const chips = Array.from(document.querySelectorAll('.live-chip'));
const ICON_PLAY = '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M8 5v14l11-7z"/></svg>';
const ICON_PAUSE = '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M6 5h4v14H6zM14 5h4v14h-4z"/></svg>';
function fmt(sec) {
  if (!isFinite(sec) || sec < 0) return '00:00';
  return String(Math.floor(sec / 60)).padStart(2, '0') + ':' + String(Math.floor(sec % 60)).padStart(2, '0');
}
function selectTrack(chip) {
  chips.forEach((c) => c.setAttribute('aria-checked', c === chip ? 'true' : 'false'));
  audio.src = chip.dataset.src;
  audio.load();
  liveNow.textContent = chip.dataset.name + ' — ' + chip.dataset.meta;
  liveFill.style.width = '0%';
  liveTime.textContent = '00:00 / 00:00';
  livePlay.innerHTML = ICON_PLAY;
  livePlay.setAttribute('aria-label', '播放 ' + chip.dataset.name);
}
chips.forEach((c) => c.addEventListener('click', () => {
  const wasPlaying = !audio.paused && audio.currentSrc;
  selectTrack(c);
  if (wasPlaying) { audio.play().catch(() => {}); }
}));
livePlay.addEventListener('click', () => {
  ensureAudio();
  if (actx && actx.state === 'suspended') actx.resume();
  if (!audio.src) selectTrack(chips[0]);
  if (audio.paused) audio.play().catch(() => {}); else audio.pause();
});
audio.addEventListener('play', () => { livePlay.innerHTML = ICON_PAUSE; livePlay.setAttribute('aria-label', '暂停'); });
audio.addEventListener('pause', () => { livePlay.innerHTML = ICON_PLAY; });
audio.addEventListener('timeupdate', () => {
  if (!audio.duration) return;
  liveFill.style.width = (audio.currentTime / audio.duration * 100) + '%';
  liveTime.textContent = fmt(audio.currentTime) + ' / ' + fmt(audio.duration);
});
audio.addEventListener('ended', () => { livePlay.innerHTML = ICON_PLAY; liveFill.style.width = '0%'; });
liveTrack.addEventListener('click', (e) => {
  if (!audio.duration) return;
  const r = liveTrack.getBoundingClientRect();
  audio.currentTime = Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * audio.duration;
});
selectTrack(chips[0]);

/* ---------- 频谱地平线（试听区） ---------- */
const specCanvas = document.getElementById('liveSpectrum');
const specCtx = specCanvas.getContext('2d');
const BARS = 48;
const cur = new Float32Array(BARS);
function sizeCanvas(cv) {
  const r = cv.getBoundingClientRect();
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  cv.width = Math.max(1, Math.round(r.width * dpr));
  cv.height = Math.max(1, Math.round(r.height * dpr));
  return { w: r.width, h: r.height, dpr };
}
let specSize = sizeCanvas(specCanvas);
function drawSpectrum(bands, playing) {
  const { w, h, dpr } = specSize;
  specCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
  specCtx.clearRect(0, 0, w, h);
  const base = h - 26;
  let max = 0;
  for (let i = 0; i < BARS; i++) {
    const goal = playing ? bands[i] : 0;
    cur[i] += (goal - cur[i]) * (goal > cur[i] ? 0.42 : 0.09);
    if (cur[i] > max) max = cur[i];
  }
  const rgb = themeCache.accent;
  specCtx.fillStyle = 'rgba(' + rgb + ',0.28)';
  specCtx.fillRect(0, base, w, 1);
  const gap = 3;
  const bw = Math.max(2, (w - gap * (BARS - 1)) / BARS);
  const usable = Math.max(24, base - 20);
  for (let i = 0; i < BARS; i++) {
    const x = i * (bw + gap);
    const bh = Math.max(2, cur[i] * usable);
    const alpha = 1 - (i / BARS) * 0.5;
    specCtx.fillStyle = 'rgba(' + rgb + ',' + alpha.toFixed(3) + ')';
    specCtx.fillRect(x, base - bh, bw, bh);
    specCtx.fillStyle = 'rgba(' + rgb + ',0.10)';
    specCtx.fillRect(x, base + 3, bw, Math.min(18, bh * 0.35));
  }
  if (!playing && max < 0.01) {
    const x = w * (0.5 + 0.34 * Math.sin(performance.now() / 1000 * 0.8));
    const g = specCtx.createRadialGradient(x, base, 1, x, base, 14);
    g.addColorStop(0, 'rgba(' + rgb + ',0.75)');
    g.addColorStop(1, 'rgba(' + rgb + ',0)');
    specCtx.fillStyle = g;
    specCtx.beginPath(); specCtx.arc(x, base, 14, 0, Math.PI * 2); specCtx.fill();
  }
}

/* ---------- Hero 粒子背景（跟随音频） ---------- */
const fxCanvas = document.getElementById('heroFx');
const fxCtx = fxCanvas.getContext('2d');
let fxSize = sizeCanvas(fxCanvas);
const particles = [];
function seedParticles() {
  particles.length = 0;
  const n = Math.min(90, Math.round(fxSize.w / 16));
  for (let i = 0; i < n; i++) {
    particles.push({
      x: Math.random() * fxSize.w,
      y: Math.random() * fxSize.h,
      vx: (Math.random() - 0.5) * 0.28,
      vy: (Math.random() - 0.5) * 0.22,
      r: 1.2 + Math.random() * 2.6,
      a: 0.16 + Math.random() * 0.34,
      band: Math.floor(Math.random() * BARS),
      ph: Math.random() * Math.PI * 2
    });
  }
}
seedParticles();
function drawFx(bands, level) {
  const { w, h, dpr } = fxSize;
  fxCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
  fxCtx.clearRect(0, 0, w, h);
  const rgb = themeCache.accent;
  const t = performance.now() / 1000;
  for (const p of particles) {
    p.x += p.vx * (1 + level * 3.2);
    p.y += p.vy * (1 + level * 3.2);
    if (p.x < -10) p.x = w + 10;
    if (p.x > w + 10) p.x = -10;
    if (p.y < -10) p.y = h + 10;
    if (p.y > h + 10) p.y = -10;
    const e = bands[p.band] || 0;
    const pulse = 1 + e * 1.9 + Math.sin(t * 0.7 + p.ph) * 0.12;
    const alpha = Math.min(0.85, p.a * (1 + e * 2.2));
    fxCtx.fillStyle = 'rgba(' + rgb + ',' + alpha.toFixed(3) + ')';
    fxCtx.beginPath();
    fxCtx.arc(p.x, p.y, p.r * pulse, 0, Math.PI * 2);
    fxCtx.fill();
  }
}

/* ---------- 主循环 ---------- */
const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
function frame() {
  const playing = !audio.paused && !audio.ended && audio.currentSrc !== '';
  const bands = readBands(BARS);
  const level = audioLevel(bands);
  drawSpectrum(bands, playing);
  if (!reduce) drawFx(bands, playing ? level : 0);
  requestAnimationFrame(frame);
}
window.addEventListener('resize', () => {
  specSize = sizeCanvas(specCanvas);
  fxSize = sizeCanvas(fxCanvas);
  seedParticles();
});
requestAnimationFrame(frame);

'''
s = s[:old_js_start] + new_js + s[old_js_end:]

p.write_text(s, encoding="utf-8")
print("index.html patched")
