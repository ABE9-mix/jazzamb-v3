# -*- coding: utf-8 -*-
"""hero 换成 3D 功放：替换 hero-icon 标记 / CSS / 初始化脚本。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

# ---------------------------------------------------------------- 1. 脚本接入
old_script = '<script src="assets/fx/jc-pointcloud.js"></script>'
new_script = '<script src="assets/js/hero3d.js"></script>'
assert old_script in s
s = s.replace(old_script, new_script, 1)

# ---------------------------------------------------------------- 2. figure 标记
i = s.find('<figure class="hero-icon">')
j = s.find("</figure>", i) + len("</figure>")
assert i != -1 and j > i
new_fig = '''<figure class="hero-amp" id="heroAmp">
          <canvas id="heroAmpCanvas" role="img" aria-label="Juke 功放：正面偏高视角的三维产品图"></canvas>
          <img class="hero-amp-poster" src="assets/img/hero-amp-poster.webp" alt="" aria-hidden="true">
        </figure>'''
s = s[:i] + new_fig + s[j:]

# ---------------------------------------------------------------- 3. CSS 替换
i = s.find("/* ===================== Hero 图标 + 音频粒子背景 ===================== */")
j = s.find("/* ===================== 复刻 EXE 界面的演示框 ===================== */")
assert i != -1 and j > i
new_css = """/* ===================== Hero 3D 功放 ===================== */
  .hero{position:relative;overflow:hidden}
  .hero-amp{position:relative;margin:0;width:100%;z-index:2}
  .hero-amp canvas{display:block;width:100%;height:auto;aspect-ratio:16/8.6}
  .hero-amp-poster{position:absolute;inset:0;width:100%;height:100%;object-fit:contain;pointer-events:none;transition:opacity .6s ease}
  .hero-amp.live .hero-amp-poster{opacity:0}

  """
s = s[:i] + new_css + s[j:]

# ---------------------------------------------------------------- 4. JS 初始化块
i = s.find("/* ---------- Hero 图标：点云聚合（3D-ready，见 jc-pointcloud.js） ---------- */")
j = s.find("new MutationObserver(() => {\n  if (iconCloud) iconCloud.setAccent(themeCache.accent);")
assert i != -1 and j > i

new_js = '''/* ---------- Hero 3D 功放：three.js（见 assets/js/hero3d.js） ---------- */
let heroAmp = null;
(function initHeroAmp() {
  const cv = document.getElementById('heroAmpCanvas');
  const box = document.getElementById('heroAmp');
  if (!cv || !window.JukeHero3D) return;
  heroAmp = JukeHero3D.mount(cv, {
    url: 'assets/models/juke-amp.glb',
    onReady: function () { if (box) box.classList.add('live'); },
    onFail: function () { if (box) box.classList.add('failed'); }
  });
  if (heroAmp && heroAmp.setTheme) heroAmp.setTheme(document.documentElement.dataset.theme === 'light');
})();
'''
s = s[:i] + new_js + s[j:]

s = s.replace("""new MutationObserver(() => {
  if (iconCloud) iconCloud.setAccent(themeCache.accent);
  /* 页面切深浅色时同步给演示框 */""",
"""new MutationObserver(() => {
  if (heroAmp && heroAmp.setTheme) heroAmp.setTheme(document.documentElement.dataset.theme === 'light');
  /* 页面切深浅色时同步给演示框 */""", 1)

s = s.replace("window.addEventListener('resize', () => { fitDemo(); if (iconCloud) iconCloud.resize(); });",
              "window.addEventListener('resize', () => { fitDemo(); });", 1)

p.write_text(s, encoding="utf-8")
print("hero 3D 已接入")
for k in ["heroAmpCanvas", "hero3d.js", "iconCloud", "hero-icon", "icon-tile"]:
    print(" ", k, ":", "YES" if k in s else "no")
