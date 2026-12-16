# -*- coding: utf-8 -*-
"""hero 回一屏、试听区左 UI 右模型、滚动吸附、联合联动。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

def rep(old, new, count=1):
    global s
    assert old in s, "MISSING: " + old[:100]
    s = s.replace(old, new, count)

# ---------------------------------------------------------------- 1. hero 回到一屏（不 sticky）
rep(".hero{position:relative;height:210vh;padding:0}",
    ".hero{position:relative;padding:0}")
rep(".hero-stage{position:sticky;top:76px;height:calc(100vh - 76px);min-height:600px;overflow:hidden}",
    ".hero-stage{position:relative;height:calc(100vh - 76px);min-height:600px;overflow:hidden}")

# ---------------------------------------------------------------- 2. 试听区：左 UI / 右模型
old_listen = '''      <div class="demo-frame" id="demoFrame">
        <iframe id="demoIframe" src="demo/index.html?screen=now" title="Juke 桌面版界面演示"
                width="1280" height="800" allow="autoplay"></iframe>
      </div>
      <div class="demo-foot">'''
new_listen = '''      <div class="listen-grid">
        <div class="listen-ui">
          <div class="demo-frame" id="demoFrame">
            <iframe id="demoIframe" src="demo/index.html?screen=now" title="Juke 桌面版界面演示"
                    width="1280" height="800" allow="autoplay"></iframe>
          </div>
        </div>
        <aside class="listen-amp" aria-label="Juke 功放模型">
          <div class="listen-amp-stage">
            <canvas id="listenAmpCanvas" role="img" aria-label="Juke 功放：音量旋钮与面板按键随左侧软件界面联动"></canvas>
          </div>
          <div class="listen-amp-cap">
            <span class="k">Concept-01</span>
            <span class="t">自动合成器功放</span>
          </div>
          <p class="listen-amp-hint">拖动音量，功放旋钮跟着转；点播放、换气氛，面板灯条与按键会响应。</p>
        </aside>
      </div>
      <div class="demo-foot">'''
rep(old_listen, new_listen)

# listen CSS（插在演示框样式之后）
rep("  .demo-open:hover{text-decoration:underline}\n",
    """  .demo-open:hover{text-decoration:underline}

  /* ---------- 试听区：左软件 UI，右功放模型 ---------- */
  .listen-grid{display:grid;grid-template-columns:minmax(0,1.08fr) minmax(0,.92fr);gap:32px;align-items:center}
  .listen-ui{min-width:0}
  .listen-amp{min-width:0;display:flex;flex-direction:column;align-items:center;text-align:center}
  .listen-amp-stage{width:100%;position:relative}
  #listenAmpCanvas{display:block;width:100%;height:auto;aspect-ratio:16/7.6}
  .listen-amp-cap{display:flex;flex-direction:column;align-items:center;gap:4px;margin-top:8px}
  .listen-amp-cap .k{font-family:var(--mono);font-size:12px;letter-spacing:.16em;text-transform:uppercase;color:var(--dim)}
  .listen-amp-cap .t{font-size:16px;color:var(--text);letter-spacing:.02em}
  .listen-amp-hint{margin-top:10px;max-width:24em;font-size:14px;line-height:1.8;color:var(--dim)}
""")

# 响应式
rep("    .concept,.hw{grid-template-columns:1fr;gap:56px}\n    .hero-copy{width:min(520px,60vw)}",
    "    .concept,.hw{grid-template-columns:1fr;gap:56px}\n    .hero-copy{width:min(520px,60vw)}\n    .listen-grid{grid-template-columns:1fr;gap:40px}")

# ---------------------------------------------------------------- 3. JS：滚动吸附 + 试听联动
rep("""window.addEventListener('resize', () => { fitDemo(); });
""",
"""window.addEventListener('resize', () => { fitDemo(); });

/* ---------- 滚动吸附：滚轮滚几格 → 平滑吸到下一屏 ---------- */
(function () {
  let lockUntil = 0, acc = 0, lastWheel = 0, gapTimer = 0, gestureUsed = false;
  const viewH = function () { return Math.max(1, window.innerHeight); };
  const maxScroll = function () { return Math.max(0, document.documentElement.scrollHeight - window.innerHeight); };

  function jump(dir) {
    const h = viewH();
    const cur = window.scrollY;
    let target;
    if (dir > 0) target = (Math.floor((cur + 1) / h) + 1) * h - 1;
    else target = (Math.ceil((cur - 1) / h) - 1) * h;
    target = Math.max(0, Math.min(maxScroll(), target));
    if (Math.abs(target - cur) < 2) return;
    window.scrollTo({ top: target, behavior: 'smooth' });
    lockUntil = performance.now() + 700;
  }

  function onWheel(e) {
    if (e.ctrlKey) return;               /* 触控板捏合缩放 */
    e.preventDefault();
    const now = performance.now();
    clearTimeout(gapTimer);
    gapTimer = setTimeout(function () { gestureUsed = false; acc = 0; }, 160);
    if (gestureUsed || now < lockUntil) return;
    if (now - lastWheel > 160) acc = 0;
    lastWheel = now;
    acc += e.deltaY;
    if (Math.abs(acc) < 24) return;
    gestureUsed = true;
    const dir = acc > 0 ? 1 : -1;
    acc = 0;
    jump(dir);
  }
  window.addEventListener('wheel', onWheel, { passive: false });
  /* iframe（软件 UI）上滚轮同样翻屏 */
  const fr = document.getElementById('demoIframe');
  if (fr) fr.addEventListener('load', function () {
    try { fr.contentWindow.addEventListener('wheel', onWheel, { passive: false }); } catch (err) { /* 忽略 */ }
  });
})();

/* ---------- 试听区右侧功放：跟左侧软件 UI 联动（音量旋钮 / 播放 / 气氛按键） ---------- */
let listenAmp = null;
(function initListenAmp() {
  const cv = document.getElementById('listenAmpCanvas');
  if (!cv || !window.JukeHero3D) return;
  listenAmp = JukeHero3D.mount(cv, {
    url: 'assets/models/juke-amp.glb',
    onReady: function () { if (listenAmp && listenAmp.setVolume) listenAmp.setVolume(0.72); }
  });
  if (listenAmp && listenAmp.setTheme) listenAmp.setTheme(document.documentElement.dataset.theme === 'light');

  const iframe = document.getElementById('demoIframe');
  const ATMO = ['morning', 'day', 'evening', 'night', 'empty'];
  let lastKey = '';
  setInterval(function () {
    try {
      const d = iframe && iframe.contentWindow && iframe.contentWindow.__jukeDemo;
      if (!d || !listenAmp || !listenAmp.setVolume) return;
      const key = d.volume + '|' + (d.running ? 1 : 0) + '|' + d.atmosphere;
      if (key === lastKey) return;
      lastKey = key;
      listenAmp.setVolume((Number(d.volume) || 0) / 100);
      listenAmp.setRunning(!!d.running);
      listenAmp.setAtmosphere(ATMO.indexOf(d.atmosphere));
    } catch (e) { /* 忽略 */ }
  }, 100);
})();
""")

# 主题 observer 里也更新 listenAmp
rep("""new MutationObserver(() => {
  if (heroAmp && heroAmp.setTheme) heroAmp.setTheme(document.documentElement.dataset.theme === 'light');
  /* 页面切深浅色时同步给演示框 */""",
"""new MutationObserver(() => {
  if (heroAmp && heroAmp.setTheme) heroAmp.setTheme(document.documentElement.dataset.theme === 'light');
  if (listenAmp && listenAmp.setTheme) listenAmp.setTheme(document.documentElement.dataset.theme === 'light');
  /* 页面切深浅色时同步给演示框 */""")

# 锚点滚动给吸顶导航留位
rep("html{scroll-behavior:smooth;background:var(--bg)}",
    "html{scroll-behavior:smooth;scroll-padding-top:76px;background:var(--bg)}")

p.write_text(s, encoding="utf-8")
print("index.html patched: snap + listen layout + linkage")

# ---------------------------------------------------------------- 4. demo 暴露状态
d = Path(r"F:\Audio\jazzamb-v3\docs\demo\index.html")
t = d.read_text(encoding="utf-8")
anchor = "  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);\n  else init();\n})();"
assert anchor in t
t = t.replace(anchor, """  /* 供父页面（介绍页）读取：音量 / 播放 / 气氛 → 驱动右侧功放模型 */
  window.__jukeDemo = {
    get volume() { return state.volume; },
    get running() { return state.running; },
    get atmosphere() { return state.atmosphere; }
  };

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();""", 1)
d.write_text(t, encoding="utf-8")
print("demo/index.html: __jukeDemo exposed")
