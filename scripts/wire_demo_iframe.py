# -*- coding: utf-8 -*-
"""发布页：#listen 换成「复刻 EXE 界面」的 iframe demo；父页只保留主题缓存 + 图标点云 + 频谱消息。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

# ---------------------------------------------------------------- 1. #listen 内容
i = s.find('  <section id="listen">')
j = s.find('  <!-- ================= IDEA ================= -->')
assert i != -1 and j > i, "listen block"

listen = '''  <section id="listen">
    <div class="wrap">
      <div class="sec-head">
        <div>
          <div class="eyebrow">Live demo</div>
          <h2>体验即时即兴音乐</h2>
        </div>
        <p>下面就是桌面版界面本身：点播放键听预录的三段引擎输出，频谱、地平线、小节号都由页面实时绘制；左侧导航轨可以切到演奏和设置。</p>
      </div>

      <div class="demo-frame" id="demoFrame">
        <iframe id="demoIframe" src="demo/index.html?screen=now" title="Juke 桌面版界面演示"
                width="1280" height="800" loading="lazy" allow="autoplay"></iframe>
      </div>
      <div class="demo-foot">
        <span class="demo-hint">演示里是预录的三段引擎输出（日系俱乐部爵士 / 美式摇摆 / 高潮段），不是实时生成。</span>
        <a class="demo-open" href="demo/index.html" target="_blank" rel="noopener">在新窗口打开完整演示</a>
      </div>
    </div>
  </section>

'''
s = s[:i] + listen + s[j:]

# ---------------------------------------------------------------- 2. CSS
old_live_css_start = s.find("  /* ===================== 实时渲染试听 ===================== */")
old_live_css_end = s.find("  @media(max-width:680px){")
if old_live_css_start != -1 and old_live_css_end > old_live_css_start:
    s = s[:old_live_css_start] + s[old_live_css_end:]

css = """
  /* ===================== 复刻 EXE 界面的演示框 ===================== */
  .demo-frame{
    position:relative;width:100%;border-radius:var(--radius);overflow:hidden;
    background:var(--surface);
    box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--accent) 12%,transparent);
  }
  .demo-frame iframe{
    display:block;border:0;width:1280px;height:800px;transform-origin:top left;
    background:var(--surface);
  }
  .demo-foot{
    margin-top:18px;display:flex;justify-content:space-between;align-items:center;
    gap:20px;flex-wrap:wrap;font-size:14px;color:var(--dim);line-height:1.8;
  }
  .demo-open{color:var(--accent);white-space:nowrap}
  .demo-open:hover{text-decoration:underline}
"""
k = s.find("</style>")
assert k != -1
s = s[:k] + css + "\n" + s[k:]

# ---------------------------------------------------------------- 3. 主脚本：只留必要部分
a = s.find("/* ---------- 主题色缓存 ---------- */")
b = s.find("</script>", a)
assert a != -1 and b > a, "main script"

main_js = r'''/* ---------- 主题色缓存 ---------- */
const themeCache = { accent: '232,163,61', value: '' };
function refreshTheme() {
  const raw = getComputedStyle(document.documentElement).getPropertyValue('--accent').trim();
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

/* ---------- Hero 图标：点云聚合（3D-ready，见 jc-pointcloud.js） ---------- */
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
(function initIconCloud() {
  const cv = document.getElementById('iconCloud');
  const tile = document.getElementById('iconTile');
  if (!cv || !window.JukePointCloud) return;
  try {
    const src = JukePointCloud.sampleIcon(JUKE_ICON, { size: 200 });
    iconCloud = new JukePointCloud.PointCloud(cv, {
      dist: 2.7, tintSize: 1.9, tintAlpha: 0.42,
      accent: themeCache.accent,
      onReady: function () { if (tile) tile.classList.add('clouded'); }
    });
    iconCloud.setSource(src);
    iconCloud.start();
  } catch (e) { iconCloud = null; }
})();
new MutationObserver(() => { if (iconCloud) iconCloud.setAccent(themeCache.accent); })
  .observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });

/* ---------- 演示框：等比缩放，保持 1280×800 的原始布局 ---------- */
const demoFrame = document.getElementById('demoFrame');
const demoIframe = document.getElementById('demoIframe');
function fitDemo() {
  if (!demoFrame || !demoIframe) return;
  const w = demoFrame.clientWidth;
  const scale = Math.min(1, w / 1280);
  demoIframe.style.transform = 'scale(' + scale + ')';
  demoFrame.style.height = Math.round(800 * scale) + 'px';
}
fitDemo();
window.addEventListener('resize', () => { fitDemo(); if (iconCloud) iconCloud.resize(); });

/* ---------- 接收演示框里的频谱，驱动 hero 点云 ---------- */
let liveBands = null, liveLevel = 0;
window.addEventListener('message', function (e) {
  const d = e.data;
  if (!d || d.type !== 'juke-audio') return;
  liveBands = d.bands;
  liveLevel = d.playing ? d.level : 0;
});
(function pump() {
  if (iconCloud) iconCloud.setAudio(liveBands, liveLevel);
  requestAnimationFrame(pump);
})();

'''
s = s[:a] + main_js + s[b:]

p.write_text(s, encoding="utf-8")
print("index.html: demo iframe wired, parent script slimmed")
