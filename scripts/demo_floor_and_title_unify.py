# -*- coding: utf-8 -*-
"""03 标题与 02 主陈述块统一；新增 03 demo 平贴地面（相机投影驱动 CSS matrix3d 的 iframe 覆盖层，保留交互；?demo=window 回退旧窗口版）。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

# ---------------- 1) CSS：追加在 </style> 前 ----------------
css_add = r'''
/* ---------- 03 试听：标题块与 02 Why jazz 主陈述块统一（2px 琥珀竖线 + 30px 大标签） ---------- */
@media (min-width:681px){
  .scene-listen .listen-grid{padding-top:100px}
  .scene-listen .listen-head{
    display:block; padding:2px 0 2px 24px; border-left:2px solid var(--md-primary);
  }
  .scene-listen .listen-head .eyebrow{margin-bottom:16px}
  .scene-listen .listen-head h2{
    font-size:var(--fs-quote);line-height:1.05;font-weight:600;letter-spacing:-.01em;white-space:normal;
    text-shadow:0 2px 12px rgba(0,0,0,.5);
  }
  .scene-listen .listen-head h2 .m-break{display:inline}
  .scene-listen .listen-head h2 .m-break + .m-break{margin-left:.32em}
}
@media (max-width:680px){
  .scene-listen .listen-head{padding:2px 0 2px 16px;border-left:2px solid var(--md-primary)}
}

/* ---------- 03 试听：demo 平贴地面（three.js 相机投影驱动 matrix3d；iframe 仍是 DOM，交互保留）
   仅在 3D 就绪且宽 ≥681 时由 JS 打开 html[data-demo="floor"]；?demo=window 回到旧窗口版 ---------- */
html[data-demo="floor"] .scene-listen .demo-window{
  position:absolute; left:0; top:0; right:auto; bottom:auto;
  width:1200px; height:500px; max-width:none; margin:0;
  border-radius:0; overflow:hidden; background:var(--md-surface);
  box-shadow:0 0 0 1px rgba(255,255,255,.06);
  transform-origin:0 0; will-change:transform;
  transform:matrix3d(1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1);
}
html[data-demo="floor"] .scene-listen .demo-window .demo-bar{display:none}
html[data-demo="floor"] .scene-listen .demo-window .demo-viewport{width:1200px;height:500px;aspect-ratio:auto}
html[data-demo="floor"] .scene-listen .demo-window iframe{width:1200px!important;height:500px!important;transform:none!important}
'''
idx = s.rfind("</style>")
assert idx != -1
s = s[:idx] + css_add + s[idx:]

# ---------------- 2) JS：fitDemo 里 floor 模式跳过缩放 ----------------
old_fit = """  function fitDemo() {
    if (!demoFrame || !demoViewport) return;
    var w = demoViewport.clientWidth;"""
new_fit = """  function fitDemo() {
    if (!demoFrame || !demoViewport) return;
    if (document.documentElement.getAttribute("data-demo") === "floor") { demoFrame.style.transform = ""; return; }
    var w = demoViewport.clientWidth;"""
assert old_fit in s
s = s.replace(old_fit, new_fit, 1)

# ---------------- 3) JS：floor 模块（插在 resize fitDemo 之后） ----------------
anchor = '  window.addEventListener("resize", fitDemo, { passive: true });\n'
assert anchor in s
floor_js = anchor + r'''
  /* ---------- 03 demo 平贴地面（尝试版）：用当前相机把地面矩形投影成屏幕四角 → homography → CSS matrix3d。
     短边（500，UI 高）沿产品长边（世界 X），长边（1200）沿地面纵深 Z；iframe 仍是 DOM，交互/滚轮转发不变。
     ?demo=window 回到旧窗口版；window.__jukeDemoFloor.rect 可在控制台微调 {xc, zc, s} 后调 refresh()。 ---------- */
  var demoWin = document.getElementById("demoWindow");
  var demoFloor = {
    wanted: !/[?&]demo=window\b/.test(location.search),
    on: false,
    rect: { xc: -0.45, zc: 0.95, s: 0.00105 },
    last: "",
    refresh: function () { updateDemoFloor(); }
  };
  window.__jukeDemoFloor = demoFloor;

  function floorPoint(u, v) {
    var r = demoFloor.rect;
    return [r.xc + (v - 250) * r.s, 0, r.zc - (u - 600) * r.s];
  }
  function projectToScreen(P, V, p, W, H) {
    var x = p[0], y = p[1], z = p[2];
    var vx = V[0] * x + V[4] * y + V[8] * z + V[12];
    var vy = V[1] * x + V[5] * y + V[9] * z + V[13];
    var vz = V[2] * x + V[6] * y + V[10] * z + V[14];
    var vw = V[3] * x + V[7] * y + V[11] * z + V[15];
    var cx = P[0] * vx + P[4] * vy + P[8] * vz + P[12] * vw;
    var cy = P[1] * vx + P[5] * vy + P[9] * vz + P[13] * vw;
    var cw = P[3] * vx + P[7] * vy + P[11] * vz + P[15] * vw;
    if (cw <= 0.000001) return null;
    return [(cx / cw * 0.5 + 0.5) * W, (1 - (cy / cw * 0.5 + 0.5)) * H];
  }
  /* 单位方 [0,1]² → 四边形（Heckbert）：x=(a s+b t+c)/(g s+h t+1), y=(d s+e t+f)/(g s+h t+1) */
  function squareToQuad(x0, y0, x1, y1, x2, y2, x3, y3) {
    var dx1 = x1 - x2, dy1 = y1 - y2;
    var dx2 = x3 - x2, dy2 = y3 - y2;
    var dx3 = x0 - x1 + x2 - x3, dy3 = y0 - y1 + y2 - y3;
    if (Math.abs(dx3) < 1e-12 && Math.abs(dy3) < 1e-12) {
      return [x1 - x0, x3 - x0, x0, y1 - y0, y3 - y0, y0, 0, 0];
    }
    var den = dx1 * dy2 - dx2 * dy1;
    if (Math.abs(den) < 1e-12) return null;
    var g = (dx3 * dy2 - dx2 * dy3) / den;
    var h = (dx1 * dy3 - dx3 * dy1) / den;
    return [x1 - x0 + g * x1, x3 - x0 + h * x3, x0,
            y1 - y0 + g * y1, y3 - y0 + h * y3, y0, g, h];
  }
  function updateDemoFloor() {
    if (!demoWin) return;
    var can = demoFloor.wanted && ampReady && window.innerWidth >= 681;
    var cam = can && window.AmpAnim && window.AmpAnim._debug && window.AmpAnim._debug.ctx && window.AmpAnim._debug.ctx.camera;
    if (!cam) can = false;
    if (!can) {
      if (demoFloor.on) {
        demoFloor.on = false;
        document.documentElement.removeAttribute("data-demo");
        demoWin.style.transform = "";
        demoFloor.last = "";
        fitDemo();
      }
      return;
    }
    if (!demoFloor.on) {
      demoFloor.on = true;
      document.documentElement.setAttribute("data-demo", "floor");
    }
    var W = window.innerWidth, H = window.innerHeight;
    var P = cam.projectionMatrix.elements, V = cam.matrixWorldInverse.elements;
    var c00 = projectToScreen(P, V, floorPoint(0, 0), W, H);
    var c10 = projectToScreen(P, V, floorPoint(1200, 0), W, H);
    var c11 = projectToScreen(P, V, floorPoint(1200, 500), W, H);
    var c01 = projectToScreen(P, V, floorPoint(0, 500), W, H);
    if (!c00 || !c10 || !c11 || !c01) return;
    var q = squareToQuad(c00[0], c00[1], c10[0], c10[1], c11[0], c11[1], c01[0], c01[1]);
    if (!q) return;
    var a = q[0] / 1200, b = q[1] / 500, c = q[2];
    var d = q[3] / 1200, e = q[4] / 500, f = q[5];
    var g = q[6] / 1200, h = q[7] / 500;
    var m = "matrix3d(" + [a, d, 0, g, b, e, 0, h, 0, 0, 1, 0, c, f, 0, 1].join(",") + ")";
    if (m !== demoFloor.last) { demoFloor.last = m; demoWin.style.transform = m; }
  }
  window.addEventListener("resize", function () { updateDemoFloor(); }, { passive: true });
'''
s = s.replace(anchor, floor_js, 1)

# ---------------- 4) JS：drawFrame 里每帧更新 ----------------
old_draw = """      else if (typeof api.setFrame === "function") api.setFrame(f);
    } catch (err) {
      markError();
      return;
    }"""
new_draw = """      else if (typeof api.setFrame === "function") api.setFrame(f);
    } catch (err) {
      markError();
      return;
    }
    try { updateDemoFloor(); } catch (e) {}"""
assert old_draw in s
s = s.replace(old_draw, new_draw, 1)

p.write_text(s, encoding="utf-8")
print("03 title unified + demo floor overlay added")
