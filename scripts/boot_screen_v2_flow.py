# -*- coding: utf-8 -*-
"""启动屏重做 v2：克制版 —— 白色单行大标题 + FLOW 渐变（Untitled blend 配方，canvas 2D 移植）。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

# ---------------- 1) CSS ----------------
i = s.find("/* ---------- 启动屏")
j = s.find("</style>", i)
assert i != -1 and j != -1
new_css = '''/* ---------- 启动屏：白色单行大标题；背景 = FLOW 渐变（配方 Untitled blend，canvas 2D 移植） ---------- */
html.boot-lock{overflow:hidden}
html.boot-lock body > :not(.boot-screen){visibility:hidden}
.boot-screen{
  position:fixed;inset:0;z-index:95;overflow:hidden;isolation:isolate;
  display:flex;align-items:center;justify-content:center;
  padding:0 clamp(16px,3vw,40px);
  background:#14181F;
  color:var(--md-on-surface);
  opacity:1;visibility:visible;
  transition:opacity .6s var(--ease) .25s,visibility 0s linear .85s;
}
.boot-screen.is-done{opacity:0;visibility:hidden;pointer-events:none}
.boot-flow{position:absolute;inset:0;z-index:0;width:100%;height:100%;display:block}
.boot-screen::after{content:"";position:absolute;inset:0;z-index:1;pointer-events:none;
  background:radial-gradient(ellipse 78% 68% at 50% 52%,rgba(5,7,10,.50) 0%,rgba(5,7,10,.26) 55%,rgba(5,7,10,0) 100%)}
.boot-slogan{
  position:relative;z-index:2;margin:0;text-align:center;white-space:nowrap;
  font-family:var(--font);font-size:clamp(26px,8.4vw,120px);line-height:1.05;font-weight:800;letter-spacing:-.04em;
  color:var(--md-on-surface);
  text-shadow:0 2px 34px rgba(0,0,0,.45);
  animation:bootSloganIn .9s cubic-bezier(.16,1,.3,1) .08s backwards;
  transition:opacity .5s ease .05s,transform .8s var(--ease),letter-spacing .8s var(--ease);
}
@keyframes bootSloganIn{from{opacity:0;transform:translate3d(0,.16em,0)}to{opacity:1;transform:none}}
.boot-screen.is-done .boot-slogan{opacity:0;transform:scale(1.05);letter-spacing:-.02em}
.boot-skip{all:unset;position:absolute;right:clamp(14px,2.2vw,28px);bottom:clamp(12px,2vw,24px);z-index:3;
  cursor:pointer;padding:8px 10px;border-radius:var(--shape-sm);font-size:var(--fs-12);line-height:1.4;
  color:var(--md-on-surface-variant);opacity:.55;transition:opacity .2s var(--ease),color .2s var(--ease)}
.boot-skip:hover{opacity:1;color:var(--md-on-surface)}
.boot-skip:focus-visible{outline:2px solid var(--md-primary);outline-offset:2px}
@media (prefers-reduced-motion:reduce){
  .boot-slogan{animation:none}
  .boot-screen{transition-duration:.2s}
  .boot-screen.is-done .boot-slogan{transform:none}
}
'''
s = s[:i] + new_css + s[j:]

# ---------------- 2) HTML ----------------
a = s.find('<div class="boot-screen"')
b = s.find("<!-- ====", a)
assert a != -1 and b != -1
new_html = '''<div class="boot-screen" id="bootScreen" role="status" aria-live="polite" aria-label="正在创建氛围爵士体验">
  <canvas class="boot-flow" id="bootFlow" aria-hidden="true"></canvas>
  <h1 class="boot-slogan">正在创建氛围爵士体验</h1>
  <button type="button" class="boot-skip" id="bootSkip">跳过</button>
</div>

'''
s = s[:a] + new_html + s[b:]

# ---------------- 3) JS ----------------
c = s.find("/* 启动屏：在「01 封面 + 02 理念」两态烘焙贴图就绪前锁住滚动")
d = s.find("</script>", c)
assert c != -1 and d != -1
new_js = r'''/* 启动屏：FLOW 渐变（配方 Untitled blend）+ 白色单行大标题；01 封面 + 02 理念 的烘焙贴图就绪才放行滚动 */
(function () {
  var el = document.getElementById("bootScreen");
  if (!el) return;
  var stageEl = document.getElementById("stage");
  var skipBtn = document.getElementById("bootSkip");
  var cv = document.getElementById("bootFlow");
  var ctx = cv && cv.getContext ? cv.getContext("2d") : null;
  var locked = true;
  var pollTimer = 0, capTimer = 0, exitTimer = 0;
  var raf = 0, exiting = false, exitStart = 0;
  var reduced = false;
  try { reduced = !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches); } catch (e0) {}

  /* 深链 ?p=（直接跳到某进度）不挡 */
  try {
    var qp = new URLSearchParams(location.search).get("p");
    if (qp !== null && qp !== "") { document.documentElement.classList.remove("boot-lock"); el.parentNode.removeChild(el); return; }
  } catch (e1) {}

  document.documentElement.classList.add("boot-lock");
  capTimer = setTimeout(release, 8000);
  skipBtn.addEventListener("click", release);
  window.addEventListener("keydown", function (e) {
    if (!locked) return;
    var k = e.key;
    if (k === "ArrowDown" || k === "ArrowUp" || k === "PageDown" || k === "PageUp" || k === "Home" || k === "End" || k === " ") e.preventDefault();
  }, true);

  /* ---------- FLOW 渐变（从 gradient-lab 配方“Untitled blend”移植，算法逐式对应原 renderer） ---------- */
  var F_STOPS = ["#14181F", "#1E50A2", "#E8A33D", "#4A3415"];
  var F_DIVS = [0.25, 0.5, 0.75];
  var F_MESH = [[97, 3.1743308832346537], [35.73165590984983, 75.72066361595606], [64.77675116361759, 23.627316374817447], [26.536252137798876, 89.7220376400926]];
  var F_PARAMS = { scale: 50, distortion: 60, swirl: 10 };
  var F_START = 45.361675999998845, F_SPEED = 30, F_SE = 20.75, F_XR = 0.2;

  function fFe(e) { var t = parseInt(e.slice(1), 16); return [t >> 16 & 255, t >> 8 & 255, t & 255]; }
  function frt(e) { return e - Math.floor(e); }
  function fde(e) { var t = Math.min(1, Math.max(0, e)); return t * t * (3 - 2 * t); }
  function fDn(e, t) { var n = e * .37, a = .6 + frt(e / 3) * .9, o = .8 + frt((e + 1) / 4); return [.5 + .5 * Math.sin(t * a + n), .5 + .5 * Math.cos(t * o + n * 1.5)]; }
  function fdn(e) { var a = [], i; for (i = 0; i < Math.max(0, e - 1); i++) a.push((i + 1) / e); return a; }
  function fWt(e, t) { var a = [0]; if (t && t.length === e - 1) a = a.concat(t); else a = a.concat(fdn(e)); a.push(1); return a; }
  function fun(e, t, n) { var a = fWt(e, t); return (a[n + 1] - a[n]) * e; }

  function flowPaint(c, W, H, t) {
    var d = F_STOPS.length, ccol = F_STOPS.map(fFe);
    var u = F_PARAMS.distortion / 100, p = F_PARAMS.swirl / 100, m = .4 + F_PARAMS.scale / 100 * 1.2;
    var h = F_STOPS.map(function (_, L) {
      var A = F_MESH[L];
      if (!A) return fDn(L, t);
      var R = fDn(L, t), x = fDn(L, F_SE);
      return [(A[0] / 100 - .5) / m + .5 + F_XR * (R[0] - x[0]) / m, (A[1] / 100 - .5) / m + .5 + F_XR * (R[1] - x[1]) / m];
    });
    var g = F_STOPS.map(function (_, L) { return fun(d, F_DIVS, L); });
    var img = c.createImageData(W, H), b = img.data;
    var y, A, a2;
    for (y = 0; y < H; y++) {
      var L = (y + .5) / H;
      for (A = 0; A < W; A++) {
        var R = ((A + .5) / W - .5) / m + .5, x = (L - .5) / m + .5;
        var k = fde(Math.hypot(R - .5, x - .5)), S = 1 - k;
        for (a2 = 1; a2 <= 2; a2++) {
          R += u * S / a2 * Math.sin(t + a2 * .4 * fde(x)) * Math.cos(.2 * t + a2 * 2.4 * fde(x));
          x += u * S / a2 * Math.cos(t + a2 * 2 * fde(R));
        }
        var F = 3 * p * k, M = Math.cos(-F), E = Math.sin(-F), v = R - .5, w = x - .5;
        R = M * v - E * w + .5; x = E * v + M * w + .5;
        var C = 0, N = 0, I = 0, P = 0, o;
        for (o = 0; o < d; o++) {
          var D = R - h[o][0], $ = x - h[o][1], _ = D * D + $ * $;
          var Hh = g[o] / (_ + 1e-4);
          C += ccol[o][0] * Hh; N += ccol[o][1] * Hh; I += ccol[o][2] * Hh; P += Hh;
        }
        var T = 1 / Math.max(1e-4, P), G = (y * W + A) * 4;
        b[G] = C * T; b[G + 1] = N * T; b[G + 2] = I * T; b[G + 3] = 255;
      }
    }
    c.putImageData(img, 0, 0);
  }

  var off = document.createElement("canvas");
  var octx = off.getContext ? off.getContext("2d") : null;
  var vw = 0, vh = 0, sw = 0, sh = 0;
  var flowT0 = 0, flowStart = 0, lastPaint = 0;

  function sizeFlow() {
    if (!cv || !ctx || !octx) return;
    vw = cv.clientWidth || window.innerWidth;
    vh = cv.clientHeight || window.innerHeight;
    cv.width = Math.max(1, vw); cv.height = Math.max(1, vh);
    var gs = Math.max(2, Math.round(vw / 440));
    sw = Math.max(1, Math.round(vw / gs)); sh = Math.max(1, Math.round(vh / gs));
    off.width = sw; off.height = sh;
    ctx.imageSmoothingEnabled = true;
    if (flowStart) flowDraw();
  }
  function flowDraw() {
    flowPaint(octx, sw, sh, flowT0);
    ctx.imageSmoothingEnabled = true;
    ctx.drawImage(off, 0, 0, sw, sh, 0, 0, cv.width, cv.height);
  }
  function flowFrame(now) {
    raf = 0;
    if (!flowStart) flowStart = now;
    if (now - lastPaint >= 110 || !lastPaint) {
      lastPaint = now;
      flowT0 = F_START + (F_SPEED / 100 * 1.2) * ((now - flowStart) / 1000) * (exiting ? 1.8 : 1);
      flowDraw();
    }
    if (exiting && now - exitStart > 800) return;
    raf = requestAnimationFrame(flowFrame);
  }
  function stopFlow() {
    if (raf) { cancelAnimationFrame(raf); raf = 0; }
    window.removeEventListener("resize", sizeFlow);
  }

  if (ctx && octx) {
    sizeFlow();
    window.addEventListener("resize", sizeFlow);
    if (reduced) { flowT0 = F_START; flowDraw(); }
    else { flowStart = 0; lastPaint = 0; raf = requestAnimationFrame(flowFrame); }
  }

  window.__bootHero = {
    getState: function () { return { locked: locked, raf: !!raf, exiting: exiting }; }
  };

  function release() {
    if (!locked) return;
    locked = false;
    if (pollTimer) { clearInterval(pollTimer); pollTimer = 0; }
    if (capTimer) { clearTimeout(capTimer); capTimer = 0; }
    document.documentElement.classList.remove("boot-lock");
    el.classList.add("is-done");
    exiting = true;
    exitStart = performance.now();
    if (!ctx) { if (el.parentNode) el.parentNode.removeChild(el); return; }
    exitTimer = setTimeout(function () {
      stopFlow();
      if (el.parentNode) el.parentNode.removeChild(el);
    }, 1000);
  }

  function setsReady() {
    var dbg = window.AmpAnim && window.AmpAnim._debug;
    if (!dbg || typeof dbg.bakeStats !== "function") return true;
    var st;
    try { st = dbg.bakeStats(); } catch (e) { return true; }
    if (!st || st.mode !== "bake" || !st.sets) return true;
    var map = {}, i;
    for (i = 0; i < st.sets.length; i++) map[st.sets[i].name] = st.sets[i];
    var d = map.d, e = map.e;
    return !!d && !!e && d.status !== "pending" && e.status !== "pending";
  }

  pollTimer = setInterval(function () {
    if (!locked) return;
    var a = stageEl && stageEl.dataset.amp;
    if (a === "fallback") { release(); return; }
    if (a !== "ready") return;
    if (setsReady()) { release(); return; }
  }, 200);
})();
'''
s = s[:c] + new_js + s[d:]
p.write_text(s, encoding="utf-8")
print("boot screen v2 applied; len", len(s))
