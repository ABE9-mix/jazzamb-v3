# -*- coding: utf-8 -*-
"""发布页：hero 图标换成点云聚合（图标 08 · J = 萨克斯），移除 tsparticles。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

# ---------------------------------------------------------------- 1. 脚本引用
s = s.replace('<script src="assets/fx/jc-particles.js"></script>',
              '<script src="assets/fx/jc-pointcloud.js"></script>')

# ---------------------------------------------------------------- 2. hero tile：SVG 保留为无 JS 兜底
old_tile = '<div class="icon-tile" aria-hidden="true">'
new_tile = '<div class="icon-tile" id="iconTile" role="img" aria-label="Juke 图标：一支萨克斯构成的 J">\n            <canvas id="iconCloud"></canvas>'
assert old_tile in s, "icon tile"
s = s.replace(old_tile, new_tile, 1)

# 给 SVG 兜底加类名（点云就绪后淡出）
s = s.replace('<svg viewBox="0 0 24 24" role="img" aria-label="Juke 图标：一支萨克斯">',
              '<svg class="icon-fallback" viewBox="0 0 24 24" aria-hidden="true">', 1)

# ---------------------------------------------------------------- 3. CSS
css = """
  /* ---------- 图标：点云画布 + SVG 兜底 ---------- */
  .icon-tile{position:relative}
  #iconCloud{position:absolute;inset:0;width:100%;height:100%;display:block}
  .icon-fallback{position:relative;z-index:1;transition:opacity .5s ease}
  .icon-tile.clouded .icon-fallback{opacity:0}
"""
i = s.find("</style>")
assert i != -1
s = s[:i] + css + "\n" + s[i:]

# ---------------------------------------------------------------- 4. 换掉 tsparticles 块
start = s.find("/* ---------- Hero 粒子：tsparticles 3.9")
end = s.find("/* ---------- 主循环 ---------- */")
assert start != -1 and end > start, "fx block"

fx = r'''/* ---------- Hero 图标：点云聚合（3D-ready，见 jc-pointcloud.js） ---------- */
/* 图标 08 · J = 萨克斯 —— 轮廓取自 Material Design Icons · saxophone（Apache-2.0），水平镜像 */
const SAX_D = 'M4,2A1,1 0 0,0 3,3A1,1 0 0,0 4,4A3,3 0 0,1 7,7V8.66L7,15.5C7,19.1 9.9,22 13.5,22C17.1,22 20,19.1 20,15.5V13A1,1 0 0,0 21,12A1,1 0 0,0 20,11H14A1,1 0 0,0 13,12A1,1 0 0,0 14,13V15A1,1 0 0,1 13,16A1,1 0 0,1 12,15V11A1,1 0 0,0 13,10A1,1 0 0,0 12,9V8A1,1 0 0,0 13,7A1,1 0 0,0 12,6V5.5A3.5,3.5 0 0,0 8.5,2H4Z';
const DISC_D = 'M12 1A11 11 0 1 1 12 23A11 11 0 1 1 12 1Z';
const JUKE_ICON = {
  viewBox: 24,
  layers: [
    { d: DISC_D, step: 4, tone: 0 },
    { d: SAX_D, matrix: [-1, 0, 0, 1, 24, 0], step: 2, tone: 1 }
  ]
};
let iconCloud = null;
function initIconCloud() {
  const cv = document.getElementById('iconCloud');
  const tile = document.getElementById('iconTile');
  if (!cv || !window.JukePointCloud) return;
  try {
    const src = JukePointCloud.sampleIcon(JUKE_ICON, { size: 200 });
    iconCloud = new JukePointCloud.PointCloud(cv, {
      dist: 2.7,
      tintSize: 1.9,
      tintAlpha: 0.42,
      accent: themeCache.accent,
      onReady: function () { if (tile) tile.classList.add('clouded'); }
    });
    iconCloud.setSource(src);
    iconCloud.start();
  } catch (e) { iconCloud = null; }
}
initIconCloud();
new MutationObserver(() => { if (iconCloud) iconCloud.setAccent(themeCache.accent); })
  .observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });

'''
s = s[:start] + fx + s[end:]

# ---------------------------------------------------------------- 5. 主循环：驱动点云
old_loop = """  drawSpectrum(bands, playing);
  if (!reduce) driveFx(bands, playing ? level : 0);
  requestAnimationFrame(frame);"""
new_loop = """  drawSpectrum(bands, playing);
  if (iconCloud) iconCloud.setAudio(bands, playing ? level : 0);
  requestAnimationFrame(frame);"""
assert old_loop in s, "main loop"
s = s.replace(old_loop, new_loop, 1)

old_resize = "window.addEventListener('resize', () => { specSize = sizeCanvas(specCanvas); });"
new_resize = ("window.addEventListener('resize', () => {\n"
              "  specSize = sizeCanvas(specCanvas);\n"
              "  if (iconCloud) iconCloud.resize();\n"
              "});")
assert old_resize in s, "resize"
s = s.replace(old_resize, new_resize, 1)

p.write_text(s, encoding="utf-8")
print("index.html: icon cloud wired, tsparticles removed")
