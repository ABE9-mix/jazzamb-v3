# -*- coding: utf-8 -*-
"""启动屏（boot gate）：01+02 就绪前锁滚动（可跳过 / 8s 上限 / fallback 直放）；
markReady 时优先预热 02 的 d/e 套件；备用静帧已含 groundTitle → 去掉 DOM hero-ground 的 fallback 显示。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

# ---------------- 1) CSS：启动屏 + 删掉 fallback 显示 DOM hero-ground 的规则 ----------------
old_hg = '''/* 地面透视副标题只在降级静帧路径显示；loading 期间由 01 静帧海报占位（避免巨幅透视字在加载态被裁切溢出），3D 场景自带地面标题 */
#stage[data-amp="fallback"][data-scene="hero"] #stageView > .hero-ground,
#stage[data-amp="error"][data-scene="hero"] #stageView > .hero-ground{opacity:1;visibility:visible}
#stage[data-amp="ready"] #stageView > .hero-ground{opacity:0;visibility:hidden}'''
new_hg = '''/* 地面副标题只在 3D 场景里由 three.js 绘制；备用静帧已把同一标题烘焙进图，DOM 版不再显示（仍供运行时读文本） */'''
assert old_hg in s, "hg"
s = s.replace(old_hg, new_hg, 1)

boot_css = '''
/* ---------- 启动屏：等 01 封面 + 02 理念 的烘焙贴图就绪前锁住滚动（有跳过 / 8 秒上限） ---------- */
html.boot-lock{overflow:hidden}
.boot-screen{
  position:fixed;inset:0;z-index:95;display:flex;align-items:center;justify-content:center;padding:24px;
  background:
    radial-gradient(46% 42% at 70% 58%,rgba(232,163,61,.14) 0%,rgba(232,163,61,.05) 42%,transparent 74%),
    radial-gradient(38% 36% at 18% 12%,rgba(168,180,196,.07) 0%,transparent 72%),
    linear-gradient(180deg,#080B0F 0%,#0B0E12 52%,#07090D 100%);
  opacity:1;visibility:visible;
  transition:opacity .45s var(--ease),visibility 0s linear .45s;
}
.boot-screen.is-done{opacity:0;visibility:hidden;pointer-events:none}
.boot-inner{display:flex;flex-direction:column;align-items:center;gap:10px;text-align:center}
.boot-logo{display:grid;place-items:center;width:44px;height:44px;border-radius:14px;background:var(--md-primary-container);color:var(--md-primary)}
.boot-logo .icon{width:26px;height:26px;stroke-width:1.8}
.boot-title{font-size:var(--fs-quote);line-height:1.1;font-weight:600;letter-spacing:-.01em;color:var(--md-on-surface)}
.boot-sub{font-size:var(--fs-14);line-height:1.6;color:var(--md-on-surface-variant)}
.boot-track{width:min(220px,60vw);height:4px;border-radius:var(--shape-full);background:var(--md-surface-container-highest);overflow:hidden}
.boot-track i{display:block;height:100%;width:12%;border-radius:var(--shape-full);background:var(--md-primary);transition:width .3s var(--ease)}
.boot-meta{font-size:var(--fs-12);line-height:1.4;letter-spacing:.06em;color:var(--md-dim)}
.boot-skip{all:unset;cursor:pointer;font-size:var(--fs-12);line-height:1.4;color:var(--md-on-surface-variant);text-decoration:underline;padding:6px 10px;border-radius:var(--shape-sm)}
.boot-skip:hover{color:var(--md-on-surface)}
'''
idx = s.rfind("</style>")
s = s[:idx] + boot_css + s[idx:]

# ---------------- 2) HTML：body 开头插 boot screen ----------------
anchor = '<body data-scene="hero">\n'
assert anchor in s
boot_html = '''
<div class="boot-screen" id="bootScreen" role="status" aria-live="polite">
  <div class="boot-inner">
    <span class="boot-logo" aria-hidden="true"><svg class="icon" viewBox="0 0 24 24"><path d="M6 10v4M12 6v12M18 9v6"/></svg></span>
    <p class="boot-title">Juke</p>
    <p class="boot-sub" id="bootSub">正在布置舞台…</p>
    <div class="boot-track" aria-hidden="true"><i id="bootFill"></i></div>
    <p class="boot-meta">01 封面 · 02 理念</p>
    <button type="button" class="boot-skip" id="bootSkip">跳过，先看静态图</button>
  </div>
</div>
'''
s = s.replace(anchor, anchor + boot_html, 1)

# ---------------- 3) wheel 锁 ----------------
old_wheel = '''  window.addEventListener("wheel", function (e) {
    if (interceptWheel(e.deltaY, e.deltaMode, e.ctrlKey)) e.preventDefault();
  }, { passive: false });'''
new_wheel = '''  window.addEventListener("wheel", function (e) {
    if (document.documentElement.classList.contains("boot-lock")) { e.preventDefault(); return; }
    if (interceptWheel(e.deltaY, e.deltaMode, e.ctrlKey)) e.preventDefault();
  }, { passive: false });'''
assert old_wheel in s
s = s.replace(old_wheel, new_wheel, 1)

# ---------------- 4) markReady：优先预热 frame 72（02）的 d/e 套件 ----------------
old_ready = '''    if (!capi) { ampReady = false; markError(); return; }
    firstDraw = true;
    schedule();
  }'''
new_ready = '''    if (!capi) { ampReady = false; markError(); return; }
    /* 启动屏：把 02 理念（frame 72）所需的 d/e 套件提到后台队列最前，尽快达到「01+02 就绪」 */
    try { if (typeof api.setFrame === "function") api.setFrame(72); } catch (e) {}
    firstDraw = true;
    schedule();
  }'''
assert old_ready in s
s = s.replace(old_ready, new_ready, 1)

# ---------------- 5) 启动屏 JS 模块（body 末尾） ----------------
boot_js = r'''
<script>
/* 启动屏：在「01 封面 + 02 理念」两态烘焙贴图就绪前锁住滚动（可跳过 / 8 秒上限 / 降级立即放行） */
(function () {
  var el = document.getElementById("bootScreen");
  if (!el) return;
  var stageEl = document.getElementById("stage");
  var sub = document.getElementById("bootSub");
  var fill = document.getElementById("bootFill");
  var skipBtn = document.getElementById("bootSkip");
  var locked = true;
  var pollTimer = 0;
  var capTimer = 0;
  function release() {
    if (!locked) return;
    locked = false;
    if (pollTimer) { clearInterval(pollTimer); pollTimer = 0; }
    if (capTimer) { clearTimeout(capTimer); capTimer = 0; }
    document.documentElement.classList.remove("boot-lock");
    el.classList.add("is-done");
    setTimeout(function () { if (el.parentNode) el.parentNode.removeChild(el); }, 600);
  }
  /* 深链 ?p=（直接跳到某进度）不挡 */
  try {
    var qp = new URLSearchParams(location.search).get("p");
    if (qp !== null && qp !== "") { el.parentNode.removeChild(el); return; }
  } catch (e) {}

  document.documentElement.classList.add("boot-lock");
  capTimer = setTimeout(release, 8000);
  skipBtn.addEventListener("click", release);
  window.addEventListener("keydown", function (e) {
    if (!locked) return;
    var k = e.key;
    if (k === "ArrowDown" || k === "ArrowUp" || k === "PageDown" || k === "PageUp" || k === "Home" || k === "End" || k === " ") e.preventDefault();
  }, true);

  function setsReady() {
    var dbg = window.AmpAnim && window.AmpAnim._debug;
    if (!dbg || typeof dbg.bakeStats !== "function") return true;
    var st;
    try { st = dbg.bakeStats(); } catch (e) { return true; }
    if (!st || st.mode !== "bake" || !st.sets) return true;
    var map = {};
    for (var i = 0; i < st.sets.length; i++) map[st.sets[i].name] = st.sets[i];
    var d = map.d, e = map.e;
    if (d && e) fill.style.width = Math.round(Math.min(100, 30 + 70 * ((d.textures || 0) + (e.textures || 0)) / 68)) + "%";
    return !!d && !!e && d.status !== "pending" && e.status !== "pending";
  }

  pollTimer = setInterval(function () {
    if (!locked) return;
    var a = stageEl && stageEl.dataset.amp;
    if (a === "fallback") { release(); return; }
    if (a !== "ready") return;
    if (setsReady()) { release(); return; }
    sub.textContent = "正在准备 02 理念…";
  }, 200);
})();
</script>
'''
assert "</body>" in s
s = s.replace("</body>", boot_js + "</body>", 1)

p.write_text(s, encoding="utf-8")
print("boot gate + hero-ground css change applied")
