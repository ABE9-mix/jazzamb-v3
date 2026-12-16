# -*- coding: utf-8 -*-
"""回到「hero → 试听」两屏结构：同一枚模型顺时针转 60°、镜头对上旋钮按键；试听左侧悬浮 demo 窗。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")


def rep(old, new, count=1):
    global s
    assert old in s, "MISSING: " + old[:110]
    s = s.replace(old, new, count)


# ---------------------------------------------------------------- HTML
# 1) hero 内画布去掉（改为全局 fixed 画布），保留 slot
rep("""      <figure class="hero-amp" id="heroAmp" role="img" aria-label="Juke Concept-01 自动合成器功放">
        <canvas id="ampCanvas"></canvas>
        <img class="hero-amp-poster" src="assets/img/hero-amp-poster.webp" alt="" aria-hidden="true">
      </figure>""",
"""      <figure class="hero-amp" id="heroAmp" role="img" aria-label="Juke Concept-01 自动合成器功放">
        <img class="hero-amp-poster" src="assets/img/hero-amp-poster.webp" alt="" aria-hidden="true">
      </figure>""")

# 2) 删掉 hero 里的 demo 叠层
rep("""
      <div class="hero-demo">
        <div class="demo-frame" id="demoFrame">
          <iframe id="demoIframe" src="demo/index.html?screen=now" title="Juke 桌面版界面演示"
                  width="1280" height="800" allow="autoplay"></iframe>
        </div>
      </div>
""", "\n")

# 3) hero 之后插入试听段（悬浮 demo 窗），并恢复导航与编号
anchor = "  <!-- ================= IDEA ================= -->"
assert anchor in s
new_listen = """  <!-- ================= DEMO / 试听 ================= -->
  <section id="listen">
    <div class="wrap">
      <div class="listen-head">
        <div class="eyebrow">01 / Live demo</div>
        <h2>体验即时即兴音乐</h2>
      </div>
      <div class="listen-float">
        <div class="demo-frame" id="demoFrame">
          <iframe id="demoIframe" src="demo/index.html?screen=now" title="Juke 桌面版界面演示"
                  width="1280" height="800" allow="autoplay"></iframe>
        </div>
        <div class="listen-foot">
          <a class="demo-open" href="demo/index.html" target="_blank" rel="noopener">在新窗口打开完整演示</a>
        </div>
      </div>
    </div>
    <div class="listen-amp-slot" id="listenAmpSlot" aria-hidden="true"></div>
  </section>

""" + anchor
s = s.replace(anchor, new_listen, 1)

# 编号回退：01..08 → 02..09（倒序替换防撞）
for old, new in [("08 / Roadmap", "09 / Roadmap"), ("07 / Download", "08 / Download"),
                 ("06 / Hardware concept", "07 / Hardware concept"), ("05 / Engine", "06 / Engine"),
                 ("04 / Interface", "05 / Interface"), ("03 / Scenarios", "04 / Scenarios"),
                 ("02 / The loop", "03 / The loop"), ("01 / Why jazz", "02 / Why jazz")]:
    assert f'<div class="eyebrow">{old}</div>' in s, old
    s = s.replace(f'<div class="eyebrow">{old}</div>', f'<div class="eyebrow">{new}</div>', 1)

# 导航回 #listen
s = s.replace('<a href="#hero">试听</a>', '<a href="#listen">试听</a>', 1)

# ---------------------------------------------------------------- CSS
# 变量
rep("    --hero-bg:#E8A33D;\n    --hero-ink:#1A1206;",
    "    --hero-bg:#E8A33D;\n    --hero-ink:#1A1206;\n    --amp-w:min(1080px,78vw);")

# hero-amp 用 --amp-w，去掉 canvas 规则；删 hero-demo 规则
rep("""  /* 文案（左上）与软件 demo（左下叠加） */
  .hero-copy{position:absolute;left:56px;top:26px;z-index:4;width:min(540px,44vw)}
  .hero-demo{position:absolute;left:56px;bottom:26px;z-index:5;width:min(400px,36vw)}
  .hero-demo .demo-frame{box-shadow:0 6px 12px -4px rgba(60,30,0,.45),0 30px 60px -24px rgba(40,20,0,.55)}

  /* 模型主体（右侧，出血压边），相机轻拉远并聚焦旋钮/按键 */
  .hero-amp{position:absolute;right:-90px;top:50%;z-index:2;margin:0;pointer-events:none;
    transform:translateY(-50%);width:min(1080px,78vw);aspect-ratio:16/6.4}
  .hero-amp canvas{display:block;width:100%;height:auto;aspect-ratio:16/6.4}
""",
"""  /* 文案（左上） */
  .hero-copy{position:absolute;left:56px;top:26px;z-index:4;width:min(540px,44vw)}

  /* 模型主体（右侧，出血压边）：hero 的落位 */
  .hero-amp{position:absolute;right:-90px;top:50%;z-index:2;margin:0;pointer-events:none;
    transform:translateY(-50%);width:var(--amp-w);aspect-ratio:16/6.4}
""")

# 全局 fixed 画布 + #listen 样式（插在 .device 之前）
rep("  .device{position:relative;",
"""  /* ---------- 全局唯一模型画布：fixed 层 ---------- */
  #ampCanvas{position:fixed;left:0;top:0;width:var(--amp-w);height:calc(var(--amp-w)/2.5);z-index:2;
    pointer-events:none;opacity:0;will-change:transform;transition:opacity .35s ease}

  /* ---------- 试听：左侧悬浮软件 demo 窗；右侧模型（同一固定画布） ---------- */
  #listen{position:relative;z-index:3;min-height:100vh;display:flex;flex-direction:column;justify-content:center;padding:92px 0 64px;overflow:hidden}
  .listen-head{margin-bottom:22px}
  .listen-head .eyebrow{margin-bottom:12px}
  .listen-head h2{font-size:42px;line-height:1.18;letter-spacing:-.02em;font-weight:600}
  .listen-float{width:min(560px,44vw)}
  .listen-float .demo-frame{box-shadow:var(--frame-shadow-hard),var(--frame-shadow-soft)}
  .listen-foot{margin-top:14px;text-align:right}
  .listen-amp-slot{position:absolute;right:-90px;top:50%;transform:translateY(-50%);width:var(--amp-w);aspect-ratio:16/6.4;pointer-events:none}

  .device{position:relative;""")

# 响应式
rep("""    .hero-copy{width:min(460px,46vw)}
    .hero-demo{width:min(400px,40vw)}
    .hero-amp{width:min(900px,84vw);right:-120px}
""",
"""    .hero-copy{width:min(460px,46vw)}
    .listen-float{width:min(480px,46vw)}
""")

rep("""    .hero-amp{position:relative;right:auto;top:auto;transform:none;width:100%;order:2;margin:22px 0 6px}
    .hero-demo{position:static;width:100%;order:3;margin-top:8px}
    .hero-amp-label{position:static;order:4;align-items:flex-start;text-align:left;margin-top:10px}
    .hero h1{font-size:42px}""",
"""    .hero-amp{position:relative;right:auto;top:auto;transform:none;width:var(--amp-w);order:2;margin:22px auto 6px}
    .hero-amp-label{position:static;order:3;align-items:flex-start;text-align:left;margin-top:10px}
    .hero h1{font-size:42px}
    #listen{min-height:0;display:block;padding:70px 0 60px;overflow:visible}
    .listen-head h2{font-size:28px}
    .listen-float{width:100%}
    .listen-amp-slot{position:relative;right:auto;top:auto;transform:none;width:var(--amp-w);margin:22px auto 0}
    :root{--amp-w:88vw}""")

# ---------------------------------------------------------------- JS: 位移 flow（不缩放）
anchor_js = "/* hero 左侧 demo UI 的音量 / 播放 / 气氛 → 右侧模型的旋钮、灯条、按键 */"
assert anchor_js in s
flow_js = """/* 模型跨 hero → 试听：同一张 fixed 画布只做位移（不缩放）；旋转/对焦由模块按滚动进度完成 */
(function initAmpFlow() {
  const cv = document.getElementById('ampCanvas');
  const heroSlot = document.getElementById('heroAmp');
  const listenSlot = document.getElementById('listenAmpSlot');
  const listenEl = document.getElementById('listen');
  if (!cv || !heroSlot || !listenSlot || !listenEl) return;
  let A = null, B = null, split = 1;

  function measure() {
    const h = heroSlot.getBoundingClientRect();
    const l = listenSlot.getBoundingClientRect();
    A = { x: h.left + window.scrollX, y: h.top + window.scrollY };
    B = { x: l.left + window.scrollX, y: l.top + window.scrollY };
    split = Math.max(1, listenEl.offsetTop);
  }
  measure();
  window.addEventListener('resize', measure);
  window.addEventListener('load', measure);
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(measure);

  let cur = 0, last = 0, shown = false;
  function frame(now) {
    const dt = last ? Math.min(0.1, (now - last) / 1000) : 0.016;
    last = now;
    const raw = Math.max(0, Math.min(1, window.scrollY / split));
    cur += (raw - cur) * (1 - Math.exp(-dt * 7));
    if (Math.abs(raw - cur) < 0.0006) cur = raw;
    if (!A) measure();
    const x = A.x + (B.x - A.x) * cur;
    const y = A.y + (B.y - A.y) * cur - window.scrollY;
    cv.style.transform = 'translate(' + x.toFixed(2) + 'px,' + y.toFixed(2) + 'px)';
    if (!shown) { shown = true; cv.style.opacity = '1'; }
    requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);
})();

""" + anchor_js
s = s.replace(anchor_js, flow_js, 1)

p.write_text(s, encoding="utf-8")
print("index.html: two-screen hero->listen, fixed amp canvas, rotating transition")

# ---------------------------------------------------------------- hero3d module
h = Path(r"F:\Audio\jazzamb-v3\web\hero3d-build\hero3d-entry.js")
t = h.read_text(encoding="utf-8")


def hrep(old, new, count=1):
    global t
    assert old in t, "MISSING(hero3d): " + old[:110]
    t = t.replace(old, new, count)


hrep("const LOOK = new THREE.Vector3(0.06, 0.0, 0.10);   /* 看向旋钮/按键一带 */",
"""const YAW_LISTEN = -60 * Math.PI / 180;            /* 顺时针（俯视）60° */
const LOOK_HERO = new THREE.Vector3(0.06, 0.0, 0.10);   /* hero：看向旋钮/按键一带 */
/* 旋钮 + 按键带中心（模型本地坐标）；转到试听后镜头对上它 */
const OP_CENTER = new THREE.Vector3(0.095, 0.02, 0.32);
const LOOK_LISTEN = new THREE.Vector3(
  OP_CENTER.x * Math.cos(YAW_LISTEN) + OP_CENTER.z * Math.sin(YAW_LISTEN),
  OP_CENTER.y,
  -OP_CENTER.x * Math.sin(YAW_LISTEN) + OP_CENTER.z * Math.cos(YAW_LISTEN)
);""")

old_sc = """  /* ---------------- 滚动 → 模型绕竖轴转动（无缩放；相机固定） ---------------- */
  let scrollTarget = 0, scrollCur = 0;
  const YAW_SCROLL = 30 * Math.PI / 180;   /* 滚出一屏，模型转 30° */
  function readScroll() {
    scrollTarget = Math.max(0, Math.min(1, window.scrollY / Math.max(1, window.innerHeight * 0.8)));
  }"""
new_sc = """  /* ---------------- 滚动 → 模型顺时针转 60°，镜头从 hero 视角对到旋钮/按键 ---------------- */
  let scrollTarget = 0, scrollCur = 0;
  const lookCur = new THREE.Vector3().copy(LOOK_HERO);
  const listenEl = document.getElementById('listen');
  function readScroll() {
    const base = Math.max(1, (listenEl && listenEl.offsetTop) || window.innerHeight || 1);
    scrollTarget = Math.max(0, Math.min(1, window.scrollY / base));
  }"""
hrep(old_sc, new_sc)

old_fr = """      const sc = Math.max(0, Math.min(1, scrollCur));
      const eased = 1 - Math.pow(1 - sc, 3);
      pivot.rotation.y = eased * YAW_SCROLL;
      camera.position.set(0, Math.sin(ELEV) * baseDist, Math.cos(ELEV) * baseDist);
      camera.lookAt(LOOK);
      updateParts(dt);"""
new_fr = """      const sc = Math.max(0, Math.min(1, scrollCur));
      const eased = 1 - Math.pow(1 - sc, 3);
      pivot.rotation.y = eased * YAW_LISTEN;
      lookCur.copy(LOOK_HERO).lerp(LOOK_LISTEN, eased);
      camera.position.set(0, Math.sin(ELEV) * baseDist, Math.cos(ELEV) * baseDist);
      camera.lookAt(lookCur);
      updateParts(dt);"""
hrep(old_fr, new_fr)

h.write_text(t, encoding="utf-8")
print("hero3d-entry: yaw -60 + look interpolation + listen-based scroll progress")
