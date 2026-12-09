# -*- coding: utf-8 -*-
"""介绍页：图标换 MDI 萨克斯轮廓、粒子换 tsparticles、去掉待机小球。"""
import re
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

# ---------------------------------------------------------------- 1. 引入 tsparticles
old_head = "<style>"
if "jc-particles.js" not in s:
    i = s.find("</head>")
    assert i != -1
    s = s[:i] + '<script src="assets/fx/jc-particles.js"></script>\n' + s[i:]

# ---------------------------------------------------------------- 2. hero canvas → div
s = s.replace('<canvas class="hero-fx" id="heroFx" aria-hidden="true"></canvas>',
              '<div class="hero-fx" id="heroFx" aria-hidden="true"></div>')

# ---------------------------------------------------------------- 3. 图标：MDI 萨克斯
old_svg_start = s.find('<svg viewBox="0 0 24 24" role="img" aria-label="Juke 图标：一支萨克斯">')
old_svg_end = s.find("</svg>", old_svg_start)
assert old_svg_start != -1 and old_svg_end > old_svg_start, "hero svg"
new_svg = '''<svg viewBox="0 0 24 24" role="img" aria-label="Juke 图标：一支萨克斯">
              <!-- 萨克斯轮廓：Material Design Icons · saxophone（Apache-2.0） -->
              <circle cx="12" cy="12" r="11" fill="var(--accent)" fill-opacity="0.14"/>
              <g fill="none" stroke="var(--accent)" stroke-opacity="0.6" stroke-width="1.3" stroke-linecap="round">
                <path d="M13.99 9.91A3.2 3.2 0 0 1 20.01 9.91"/>
                <path d="M12.11 8.72A5.4 5.4 0 0 1 21.89 8.72"/>
              </g>
              <path fill="var(--accent)"
                    d="M4,2A1,1 0 0,0 3,3A1,1 0 0,0 4,4A3,3 0 0,1 7,7V8.66L7,15.5C7,19.1 9.9,22 13.5,22C17.1,22 20,19.1 20,15.5V13A1,1 0 0,0 21,12A1,1 0 0,0 20,11H14A1,1 0 0,0 13,12A1,1 0 0,0 14,13V15A1,1 0 0,1 13,16A1,1 0 0,1 12,15V11A1,1 0 0,0 13,10A1,1 0 0,0 12,9V8A1,1 0 0,0 13,7A1,1 0 0,0 12,6V5.5A3.5,3.5 0 0,0 8.5,2H4Z"/>
            '''
s = s[:old_svg_start] + new_svg + s[old_svg_end:]

# ---------------------------------------------------------------- 4. 去掉待机小球
old_ball = """  if (!playing && max < 0.01) {
    const x = w * (0.5 + 0.34 * Math.sin(performance.now() / 1000 * 0.8));
    const g = specCtx.createRadialGradient(x, base, 1, x, base, 14);
    g.addColorStop(0, 'rgba(' + rgb + ',0.75)');
    g.addColorStop(1, 'rgba(' + rgb + ',0)');
    specCtx.fillStyle = g;
    specCtx.beginPath(); specCtx.arc(x, base, 14, 0, Math.PI * 2); specCtx.fill();
  }
"""
assert old_ball in s, "idle ball"
s = s.replace(old_ball, "", 1)

# ---------------------------------------------------------------- 5. 粒子系统 → tsparticles
start = s.find("/* ---------- Hero 粒子背景（跟随音频） ---------- */")
end = s.find("/* ---------- 主循环 ---------- */")
assert start != -1 and end > start, "fx block"

fx = r'''/* ---------- Hero 粒子：tsparticles 3.9（MIT，官方 basic bundle + emitters） ---------- */
const fxHost = document.getElementById('heroFx');
let fxContainer = null;
function accentHex() {
  const raw = getComputedStyle(document.documentElement).getPropertyValue('--accent').trim();
  return raw || '#E8A33D';
}
async function initFx() {
  if (!window.JukeFx || !fxHost) return;
  const { tsParticles, loadBasic, loadEmittersPlugin } = window.JukeFx;
  try {
    await loadBasic(tsParticles);
    await loadEmittersPlugin(tsParticles);
  } catch (e) { return; }
  const build = async () => tsParticles.load({
    id: 'heroFx',
    options: {
      fullScreen: { enable: false },
      background: { color: 'transparent' },
      detectRetina: true,
      fpsLimit: 60,
      particles: {
        number: { value: 64, density: { enable: true, width: 1400, height: 800 } },
        color: { value: accentHex() },
        shape: { type: 'circle' },
        opacity: { value: { min: 0.12, max: 0.42 } },
        size: { value: { min: 1.4, max: 4.2 } },
        move: {
          enable: true,
          speed: { min: 0.18, max: 0.7 },
          direction: 'none',
          random: true,
          straight: false,
          outModes: { default: 'out' }
        }
      },
      interactivity: {
        events: { onHover: { enable: true, mode: 'bubble' } },
        modes: { bubble: { distance: 150, size: 6, duration: 0.6 } }
      }
    }
  });
  try { fxContainer = await build(); } catch (e) { fxContainer = null; }
}
const fxReady = initFx();

/* 音频驱动：直接改写粒子实例状态（size / opacity / move.speed） */
function driveFx(bands, level) {
  if (!fxContainer || !fxContainer.particles || !fxContainer.particles._array) return;
  const arr = fxContainer.particles._array;
  for (let i = 0; i < arr.length; i++) {
    const pt = arr[i];
    if (pt.__base === undefined) {
      pt.__base = pt.size.value;
      pt.__ob = pt.opacity.value;
      pt.__sb = pt.options.move.speed;
      pt.__band = i % BARS;
    }
    const e = bands[pt.__band] || 0;
    pt.size.value = pt.__base * (1 + e * 2.0);
    pt.opacity.value = Math.min(1, pt.__ob * (1 + e * 2.4));
    pt.options.move.speed = pt.__sb * (1 + level * 3.4);
  }
}
/* 主题变化时重建（颜色写死在实例上） */
new MutationObserver(() => {
  if (!fxContainer) return;
  try { fxContainer.destroy(); } catch (e) {}
  initFx();
}).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });

'''
s = s[:start] + fx + s[end:]

# ---------------------------------------------------------------- 6. 主循环与 resize
old_loop = """function frame() {
  const playing = !audio.paused && !audio.ended && audio.currentSrc !== '';
  const bands = readBands(BARS, playing);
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
requestAnimationFrame(frame);"""
new_loop = """function frame() {
  const playing = !audio.paused && !audio.ended && audio.currentSrc !== '';
  const bands = readBands(BARS, playing);
  const level = audioLevel(bands);
  drawSpectrum(bands, playing);
  if (!reduce) driveFx(bands, playing ? level : 0);
  requestAnimationFrame(frame);
}
window.addEventListener('resize', () => { specSize = sizeCanvas(specCanvas); });
requestAnimationFrame(frame);"""
assert old_loop in s, "main loop"
s = s.replace(old_loop, new_loop, 1)

p.write_text(s, encoding="utf-8")
print("index.html patched: tsparticles + MDI icon + ball removed")
