# -*- coding: utf-8 -*-
"""改为「同一枚模型顺流」：hero 的大模型随滚动滑到试听右侧落位；删掉第二个模型与说明文字。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")


def rep(old, new, count=1):
    global s
    assert old in s, "MISSING: " + old[:100]
    s = s.replace(old, new, count)


# 1) hero figure 只留落位 + 兜底 poster
rep("""      <figure class="hero-amp" id="heroAmp">
        <canvas id="heroAmpCanvas" role="img" aria-label="Juke 功放：正面偏高视角的三维产品图"></canvas>
        <img class="hero-amp-poster" src="assets/img/hero-amp-poster.webp" alt="" aria-hidden="true">
      </figure>""",
"""      <figure class="hero-amp" id="heroAmp" role="img" aria-label="Juke Concept-01 自动合成器功放">
        <img class="hero-amp-poster" src="assets/img/hero-amp-poster.webp" alt="" aria-hidden="true">
      </figure>""")

# 2) 试听右侧：只留落位，删掉第二个 canvas 和说明
rep("""        <aside class="listen-amp" aria-label="Juke 功放模型">
          <div class="listen-amp-stage">
            <canvas id="listenAmpCanvas" role="img" aria-label="Juke 功放：音量旋钮与面板按键随左侧软件界面联动"></canvas>
          </div>
          <div class="listen-amp-cap">
            <span class="k">Concept-01</span>
            <span class="t">自动合成器功放</span>
          </div>
          <p class="listen-amp-hint">拖动音量，功放旋钮跟着转；点播放、换气氛，面板灯条与按键会响应。</p>
        </aside>""",
"""        <div class="listen-amp-slot" id="listenAmpSlot" aria-hidden="true"></div>""")

# 3) 全局唯一画布（fixed 层）
rep("</footer>\n\n<script>", "</footer>\n\n<canvas id=\"ampCanvas\" aria-hidden=\"true\"></canvas>\n\n<script>")

# 4) 试听区 CSS
rep("""  /* ---------- 试听区：左软件 UI，右功放模型 ---------- */
  .listen-grid{display:grid;grid-template-columns:minmax(0,1.08fr) minmax(0,.92fr);gap:32px;align-items:center}
  .listen-ui{min-width:0}
  .listen-amp{min-width:0;display:flex;flex-direction:column;align-items:center;text-align:center}
  .listen-amp-stage{width:100%;position:relative}
  #listenAmpCanvas{display:block;width:100%;height:auto;aspect-ratio:16/7.6}
  .listen-amp-cap{display:flex;flex-direction:column;align-items:center;gap:4px;margin-top:8px}
  .listen-amp-cap .k{font-family:var(--mono);font-size:12px;letter-spacing:.16em;text-transform:uppercase;color:var(--dim)}
  .listen-amp-cap .t{font-size:16px;color:var(--text);letter-spacing:.02em}
  .listen-amp-hint{margin-top:10px;max-width:24em;font-size:14px;line-height:1.8;color:var(--dim)}
""",
"""  /* ---------- 试听区：左软件 UI，右侧是模型落位（hero 同一枚模型顺流下来） ---------- */
  .listen-grid{display:grid;grid-template-columns:minmax(0,1.08fr) minmax(0,.92fr);gap:32px;align-items:center}
  .listen-ui{min-width:0}
  .listen-amp-slot{width:100%;aspect-ratio:16/6.4}
  /* 全局唯一的模型画布：固定层，JS 在 hero 落位与试听落位之间插值 */
  #ampCanvas{position:fixed;left:0;top:0;width:1320px;height:528px;z-index:1;pointer-events:none;
    transform-origin:0 0;will-change:transform}
  #listen{position:relative;z-index:2}
""")

# 5) hero-amp 固定比例占位（canvas 已移走），并去掉 canvas 相关规则
rep("""  .hero-amp{position:absolute;left:50%;top:41%;z-index:2;margin:0;pointer-events:none;
    transform:translate(-50%,-50%);width:min(1320px,94vw)}
  .hero-amp canvas{display:block;width:100%;height:auto;aspect-ratio:16/6.4}
""",
"""  .hero-amp{position:absolute;left:50%;top:41%;z-index:2;margin:0;pointer-events:none;
    transform:translate(-50%,-50%);width:min(1320px,94vw);aspect-ratio:16/6.4}
""")
rep("    .hero-amp canvas{aspect-ratio:16/7}\n", "")

# 6) JS：替换 listen 联动 + hero init 为「单模型顺流 + 联动」
start = s.find("/* ---------- 试听区右侧功放：跟左侧软件 UI 联动（音量旋钮 / 播放 / 气氛按键） ---------- */")
end = s.find("new MutationObserver(() => {\n  if (heroAmp && heroAmp.setTheme)", start)
assert start != -1 and end > start

new_js = """/* ---------- Hero 3D 功放（同一枚模型：hero 居中放大 → 试听右侧落位） ---------- */
let heroAmp = null;
(function initHeroAmp() {
  const cv = document.getElementById('ampCanvas');
  if (!cv || !window.JukeHero3D) return;
  heroAmp = JukeHero3D.mount(cv, {
    url: 'assets/models/juke-amp.glb',
    onReady: function () {
      const box = document.getElementById('heroAmp');
      if (box) box.classList.add('live');
      if (heroAmp && heroAmp.setVolume) { heroAmp.setVolume(0.72); heroAmp.setAtmosphere(1); }
    },
    onFail: function () {
      const box = document.getElementById('heroAmp');
      if (box) box.classList.add('failed');
    }
  });
  if (heroAmp && heroAmp.setTheme) heroAmp.setTheme(document.documentElement.dataset.theme === 'light');
  window.__heroAmp = heroAmp;
})();

/* 模型顺流：hero 落位 → 试听落位（同一画布 + 变换插值 + 时间平滑） */
(function initAmpFlow() {
  const cv = document.getElementById('ampCanvas');
  const heroSlot = document.getElementById('heroAmp');
  const listenSlot = document.getElementById('listenAmpSlot');
  const listenEl = document.getElementById('listen');
  if (!cv || !heroSlot || !listenSlot || !listenEl) return;
  const BASE_W = 1320;
  let A = null, B = null, split = 1;

  function measure() {
    const h = heroSlot.getBoundingClientRect();
    const l = listenSlot.getBoundingClientRect();
    A = { x: h.left + window.scrollX, y: h.top + window.scrollY, w: h.width };
    B = { x: l.left + window.scrollX, y: l.top + window.scrollY, w: l.width };
    split = Math.max(1, listenEl.offsetTop);
  }
  measure();
  window.addEventListener('resize', measure);
  window.addEventListener('load', measure);
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(measure);

  let cur = 0, last = 0;
  function frame(now) {
    const dt = last ? Math.min(0.1, (now - last) / 1000) : 0.016;
    last = now;
    const raw = Math.max(0, Math.min(1, window.scrollY / split));
    cur += (raw - cur) * (1 - Math.exp(-dt * 7));
    if (Math.abs(raw - cur) < 0.0006) cur = raw;
    if (!A) measure();
    const x = A.x + (B.x - A.x) * cur;
    const y = A.y + (B.y - A.y) * cur - window.scrollY;
    const w = A.w + (B.w - A.w) * cur;
    cv.style.transform = 'translate(' + x.toFixed(2) + 'px,' + y.toFixed(2) + 'px) scale(' + (w / BASE_W).toFixed(4) + ')';
    requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);
})();

/* 试听区：左侧软件 UI 的音量 / 播放 / 气氛 → 同一枚模型的旋钮、灯条、按键 */
(function initAmpLinkage() {
  const iframe = document.getElementById('demoIframe');
  const ATMO = ['morning', 'day', 'evening', 'night', 'empty'];
  let lastKey = '';
  setInterval(function () {
    try {
      const d = iframe && iframe.contentWindow && iframe.contentWindow.__jukeDemo;
      if (!d || !heroAmp || !heroAmp.setVolume) return;
      const key = d.volume + '|' + (d.running ? 1 : 0) + '|' + d.atmosphere;
      if (key === lastKey) return;
      lastKey = key;
      heroAmp.setVolume((Number(d.volume) || 0) / 100);
      heroAmp.setRunning(!!d.running);
      heroAmp.setAtmosphere(ATMO.indexOf(d.atmosphere));
    } catch (e) { /* 忽略 */ }
  }, 100);
})();

"""
s = s[:start] + new_js + s[end:]
s = s.replace("  if (listenAmp && listenAmp.setTheme) listenAmp.setTheme(document.documentElement.dataset.theme === 'light');\n", "")

p.write_text(s, encoding="utf-8")
print("index.html: single flowing canvas + listen slot")

h = Path(r"F:\Audio\jazzamb-v3\web\hero3d-build\hero3d-entry.js")
t = h.read_text(encoding="utf-8")
old = "  const heroEl = canvas.closest('.hero');"
new = "  const heroEl = canvas.closest('.hero') || document.querySelector('.hero');"
assert old in t
h.write_text(t.replace(old, new, 1), encoding="utf-8")
print("hero3d-entry: heroEl fallback")
