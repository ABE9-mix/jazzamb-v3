# -*- coding: utf-8 -*-
"""页面：去 hero 滚动 FAB；加 fallback 三张渲染图层 + GPU/性能评估降级逻辑。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")


def rep(old, new, count=1):
    global s
    assert old in s, "MISSING: " + old[:120]
    s = s.replace(old, new, count)


# ---------- 1) 删 hero 的「向下滚动」FAB ----------
old_fab = '''        <div class="hero-bottom">
          <a class="fab fab--primary scroll-cue" href="#idea" data-goto="start" aria-label="向下滚动，进入理念">
            <span>向下滚动</span>
            <svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4L12 20M6 14L12 20L18 14"/></svg>
          </a>
          <ul class="hero-meta" aria-label="核心参数">'''
new_fab = '''        <div class="hero-bottom">
          <ul class="hero-meta" aria-label="核心参数">'''
rep(old_fab, new_fab)

rep('.hero-bottom{\n  position:absolute;left:var(--pad);right:var(--pad);bottom:28px;\n  display:flex;align-items:flex-end;justify-content:space-between;gap:var(--sp-6);\n}',
    '.hero-bottom{\n  position:absolute;left:var(--pad);right:var(--pad);bottom:28px;\n  display:flex;align-items:flex-end;justify-content:flex-end;gap:var(--sp-6);\n}')

# ---------- 2) fallback 静帧图层 HTML ----------
anchor = '    <canvas id="ampCanvas" aria-hidden="true"></canvas>'
assert anchor in s
stills_html = '''    <div class="stage-stills" aria-hidden="true">
      <img class="stage-still" data-still="hero" src="assets/img/fallback/f01.webp" alt="" decoding="async"
           onerror="if(!this.dataset.fb){this.dataset.fb='1';this.src=this.src.replace(/\\.webp$/,'.jpg');}" />
      <img class="stage-still" data-still="idea" src="assets/img/fallback/f72.webp" alt="" decoding="async" loading="lazy"
           onerror="if(!this.dataset.fb){this.dataset.fb='1';this.src=this.src.replace(/\\.webp$/,'.jpg');}" />
      <img class="stage-still" data-still="listen" src="assets/img/fallback/f96.webp" alt="" decoding="async" loading="lazy"
           onerror="if(!this.dataset.fb){this.dataset.fb='1';this.src=this.src.replace(/\\.webp$/,'.jpg');}" />
    </div>

'''
s = s.replace(anchor, stills_html + anchor, 1)

# ---------- 3) fallback 静帧 CSS ----------
css_anchor = '/* 降级：3D 不可用时的静态功放剪影 */'
assert css_anchor in s
css_add = '''/* 降级：三张 Cycles 渲染静帧（对应 3 个关键帧），代替 3D 层 */
.stage-stills{
  position:absolute;inset:0;z-index:1;pointer-events:none;
  opacity:0;visibility:hidden;transition:opacity .6s var(--ease);
}
.stage-stills .stage-still{
  position:absolute;inset:0;width:100%;height:100%;object-fit:cover;object-position:center 58%;
  opacity:0;transition:opacity .35s var(--ease);
}
#stage[data-amp="fallback"] .stage-stills{opacity:1;visibility:visible}
#stage[data-amp="fallback"][data-scene="hero"] .stage-still[data-still="hero"],
#stage[data-amp="fallback"][data-scene="idea"] .stage-still[data-still="idea"],
#stage[data-amp="fallback"][data-scene="listen"] .stage-still[data-still="listen"]{opacity:1}

'''
rep(css_anchor, css_add + css_anchor)

# 状态条配色也覆盖 fallback
rep('#stage[data-amp="error"] .stage-status i{animation:none;opacity:.8}',
    '#stage[data-amp="error"] .stage-status i,#stage[data-amp="fallback"] .stage-status i{animation:none;opacity:.8}')
rep('#stage[data-amp="error"] .stage-status{color:var(--md-on-surface)}',
    '#stage[data-amp="error"] .stage-status,#stage[data-amp="fallback"] .stage-status{color:var(--md-on-surface)}')

# ---------- 4) JS：能力评估 + 降级 + 慢帧降级 ----------
old_err = '''  function markError() {
    if (ampReady || ampFailed) return;
    ampFailed = true;
    if (failTimer) { clearTimeout(failTimer); failTimer = 0; }
    stage.dataset.amp = "error";
    if (statusText) statusText.textContent = "3D 预览未载入 · 静态示意";
  }'''
new_err = '''  function markError() {
    if (ampReady || ampFailed) return;
    ampFailed = true;
    if (failTimer) { clearTimeout(failTimer); failTimer = 0; }
    if (pollTimer) { clearInterval(pollTimer); pollTimer = 0; }
    stage.dataset.amp = "fallback";
    if (statusText) statusText.textContent = "静态预览 · 3D 已停用";
  }

  /* ---------- 客户端能力评估：无 WebGL / 软件渲染（无 GPU 加速）/ 省流 / 低内存 → 直接走渲染图 ---------- */
  var force3D = false, forceFallback = false;
  try {
    var q = new URLSearchParams(window.location.search);
    force3D = q.get("force3d") === "1";
    forceFallback = q.get("fallback") === "1";
  } catch (e2) {}
  function gpuLooksOk() {
    try {
      var tc = document.createElement("canvas");
      var gl = tc.getContext("webgl2") || tc.getContext("webgl");
      if (!gl) return false;
      var ext = gl.getExtension("WEBGL_debug_renderer_info");
      var rn = ext ? String(gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) || "") : "";
      if (/swiftshader|llvmpipe|softpipe|software|basic render/i.test(rn)) return false;
      if (navigator.connection && navigator.connection.saveData) return false;
      if (typeof navigator.deviceMemory === "number" && navigator.deviceMemory > 0 && navigator.deviceMemory < 2) return false;
      return true;
    } catch (e3) { return false; }
  }
  var allow3D = force3D ? true : (forceFallback ? false : gpuLooksOk());
  var slowDraws = 0, drawSamples = 0;

  /* 已就绪后若连续几帧渲染过慢（低端集显/被限频），降级成静帧，不再占用主线程 */
  function degradeToStills() {
    if (!allow3D || force3D) return;
    ampReady = false;
    ampFailed = true;
    if (failTimer) { clearTimeout(failTimer); failTimer = 0; }
    if (pollTimer) { clearInterval(pollTimer); pollTimer = 0; }
    stage.dataset.amp = "fallback";
    if (statusText) statusText.textContent = "静态预览 · 3D 已停用";
    if (window.AmpAnim && typeof window.AmpAnim.dispose === "function") {
      try { window.AmpAnim.dispose(); } catch (e4) {}
    }
  }'''
rep(old_err, new_err)

old_mount = '''  if (ampApi && typeof ampApi.mount === "function") {
    try {'''
new_mount = '''  if (allow3D && ampApi && typeof ampApi.mount === "function") {
    try {'''
rep(old_mount, new_mount)

# drawFrame 计时
old_draw = '''  function drawFrame(frame) {
    if (!ampReady) return;
    var api = window.AmpAnim || ampApi;
    if (!api) return;
    var f = clamp(frame, 1, 96);
    try {
      if (capi === "setFrame" && typeof api.setFrame === "function") api.setFrame(f);
      else if (typeof api.scrub === "function") api.scrub((f - 1) / 95);
      else if (typeof api.scrubProgress === "function") api.scrubProgress((f - 1) / 95);
      else if (typeof api.setFrame === "function") api.setFrame(f);
    } catch (err) {
      markError();
    }
  }'''
new_draw = '''  function drawFrame(frame) {
    if (!ampReady) return;
    var api = window.AmpAnim || ampApi;
    if (!api) return;
    var f = clamp(frame, 1, 96);
    var t0 = (allow3D && !force3D) ? performance.now() : 0;
    try {
      if (capi === "setFrame" && typeof api.setFrame === "function") api.setFrame(f);
      else if (typeof api.scrub === "function") api.scrub((f - 1) / 95);
      else if (typeof api.scrubProgress === "function") api.scrubProgress((f - 1) / 95);
      else if (typeof api.setFrame === "function") api.setFrame(f);
    } catch (err) {
      markError();
      return;
    }
    if (t0) {
      var cost = performance.now() - t0;
      drawSamples++;
      if (drawSamples > 2) {
        if (cost > 200) slowDraws++; else slowDraws = Math.max(0, slowDraws - 1);
        if (slowDraws >= 3) degradeToStills();
      }
    }
  }'''
rep(old_draw, new_draw)

p.write_text(s, encoding="utf-8")
print("page: FAB removed; fallback stills layer + capability & slow-frame fallback added")
