# -*- coding: utf-8 -*-
"""右侧导航条做全 01–06（固定全页、可点、全页高亮）；滚轮吸附起始更快（easeOutCubic + 帧跟随提速 + 立即 schedule）。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")


def rep(old, new, count=1):
    global s
    assert old in s, "MISSING: " + old[:120]
    s = s.replace(old, new, count)


# ---------------- 1) 旧 rail（3 项）从 stage-view 里移除 ----------------
old_rail = '''    <aside class="stage-rail" aria-hidden="true">
      <div class="rail-track"><i class="rail-fill"></i></div>
      <div class="rail-labels">
        <span data-rail="hero" class="is-on">01</span>
        <span data-rail="idea">02</span>
        <span data-rail="listen">03</span>
      </div>
    </aside>

'''
rep(old_rail, "")

# 新 rail 插到 <main> 之前（全页 fixed）
new_rail = '''<aside class="stage-rail" aria-label="章节导航">
  <div class="rail-track" aria-hidden="true"><i class="rail-fill"></i></div>
  <div class="rail-labels">
    <button type="button" class="rail-item is-on" data-rail="hero" data-goto="top" aria-label="01 封面">01</button>
    <button type="button" class="rail-item" data-rail="idea" data-goto="idea" aria-label="02 理念">02</button>
    <button type="button" class="rail-item" data-rail="listen" data-goto="listen" aria-label="03 试听">03</button>
    <button type="button" class="rail-item" data-rail="mechanism" data-goto="mechanism" aria-label="04 机制与循环">04</button>
    <button type="button" class="rail-item" data-rail="scenes" data-goto="scenes" aria-label="05 场景与界面">05</button>
    <button type="button" class="rail-item" data-rail="download" data-goto="download" aria-label="06 下载">06</button>
  </div>
</aside>

<main class="site-main" id="main">'''
rep('<main class="site-main" id="main">', new_rail)

# ---------------- 2) rail CSS ----------------
old_css = '''.stage-rail{
  position:absolute;right:28px;top:50%;transform:translateY(-50%);z-index:23;
  display:flex;align-items:stretch;gap:var(--sp-3);pointer-events:none;
}
.rail-track{position:relative;width:4px;height:120px;border-radius:var(--shape-full);background:var(--md-surface-container-highest);overflow:hidden}
.rail-fill{
  position:absolute;inset:0;border-radius:var(--shape-full);background:var(--md-primary);
  transform-origin:top;transform:scaleY(var(--p,0));
}
.rail-labels{
  display:flex;flex-direction:column;justify-content:space-between;align-items:flex-end;height:120px;
  font-size:var(--fs-12);line-height:1;letter-spacing:.04em;color:var(--md-on-surface-variant);
  font-variant-numeric:tabular-nums;
}
.rail-labels span{
  display:inline-flex;align-items:center;justify-content:center;height:24px;padding:0 var(--sp-2);
  border-radius:var(--shape-sm);background:rgba(21,26,33,.86);transition:background-color .3s var(--ease),color .3s var(--ease);
}
.rail-labels span.is-on{background:var(--md-primary-container);color:var(--md-on-primary-container);font-weight:600}'''
new_css = '''.stage-rail{
  position:fixed;right:28px;top:50%;transform:translateY(-50%);z-index:45;
  display:flex;align-items:stretch;gap:var(--sp-3);pointer-events:none;
}
.rail-track{position:relative;width:4px;height:auto;border-radius:var(--shape-full);background:var(--md-surface-container-highest);overflow:hidden}
.rail-fill{
  position:absolute;inset:0;border-radius:var(--shape-full);background:var(--md-primary);
  transform-origin:top;transform:scaleY(var(--p,0));
}
.rail-labels{
  display:flex;flex-direction:column;justify-content:space-between;align-items:flex-end;height:auto;gap:6px;
  font-size:var(--fs-12);line-height:1;letter-spacing:.04em;color:var(--md-on-surface-variant);
  font-variant-numeric:tabular-nums;
}
.rail-labels .rail-item{
  display:inline-flex;align-items:center;justify-content:center;height:24px;padding:0 var(--sp-2);
  border:0;border-radius:var(--shape-sm);background:rgba(21,26,33,.86);color:inherit;
  font:inherit;letter-spacing:inherit;font-variant-numeric:inherit;cursor:pointer;pointer-events:auto;
  transition:background-color .3s var(--ease),color .3s var(--ease);
}
.rail-labels .rail-item:hover{background:var(--md-surface-container-high)}
.rail-labels .rail-item.is-on{background:var(--md-primary-container);color:var(--md-on-primary-container);font-weight:600}
.rail-labels .rail-item:focus-visible{outline:2px solid var(--md-primary);outline-offset:2px}'''
rep(old_css, new_css)

# ---------------- 3) JS ----------------
rep('  var railItems = Array.prototype.slice.call(stage.querySelectorAll(".rail-labels span"));',
    '  var railItems = Array.prototype.slice.call(document.querySelectorAll(".rail-labels [data-rail]"));\n'
    '  var railEl = document.querySelector(".stage-rail");\n'
    '  var railActiveKey = "";\n'
    '  var railSections = ["mechanism", "scenes", "download"];')

# setScene 里去掉 rail 切换（交给 updateRail 统一管 01–06）
rep('''    railItems.forEach(function (el) {
      el.classList.toggle("is-on", el.getAttribute("data-rail") === name);
    });
    navItems.forEach(function (el) {''',
'''    navItems.forEach(function (el) {''')

# 新增 updateRail（放在 applyUi 后）
rep('''  function applyUi(p) {
    var scene = p < SCENE_HERO_END ? "hero" : (p < SCENE_IDEA_END ? "idea" : "listen");
    setScene(scene);
    if (Math.abs(p - lastCssP) > 0.0004) {
      lastCssP = p;
      stage.style.setProperty("--p", p.toFixed(4));
    }
  }
''',
'''  function applyUi(p) {
    var scene = p < SCENE_HERO_END ? "hero" : (p < SCENE_IDEA_END ? "idea" : "listen");
    setScene(scene);
    if (Math.abs(p - lastCssP) > 0.0004) {
      lastCssP = p;
      stage.style.setProperty("--p", p.toFixed(4));
    }
  }

  /* 右侧导航（01–06）：舞台内按场景，舞台滚出后按 04/05/06 区块位置；进度轨 = 整页滚动进度 */
  function updateRail(p, rect) {
    if (!railItems.length) return;
    var key;
    if (rect.bottom > window.innerHeight * 0.35) {
      key = p < SCENE_HERO_END ? "hero" : (p < SCENE_IDEA_END ? "idea" : "listen");
    } else {
      key = "mechanism";
      var mid = window.innerHeight * 0.42;
      for (var i = 0; i < railSections.length; i++) {
        var sec = document.getElementById(railSections[i]);
        if (sec && sec.getBoundingClientRect().top <= mid) key = railSections[i];
      }
    }
    if (key !== railActiveKey) {
      railActiveKey = key;
      railItems.forEach(function (el) { el.classList.toggle("is-on", el.getAttribute("data-rail") === key); });
    }
    if (railEl) {
      var max = Math.max(1, document.documentElement.scrollHeight - window.innerHeight);
      railEl.style.setProperty("--p", Math.min(1, Math.max(0, window.scrollY / max)).toFixed(4));
    }
  }
''')

rep('''    currentP = p;
    applyUi(p);
    if (!ampReady || !inStage) return;''',
'''    currentP = p;
    applyUi(p);
    updateRail(p, rect);
    if (!ampReady || !inStage) return;''')

# goto 支持 scenes
rep('''    else if (target === "mechanism" || target === "download") {''',
'''    else if (target === "mechanism" || target === "scenes" || target === "download") {''')

# 滚轮吸附：更快起步的缓动（easeOutCubic，起始斜率 3），且每步直接 schedule 帧更新（少一帧延迟）
rep('  function snapEase(t) { return t * t * (3 - 2 * t); }   /* smoothstep 3t^2-2t^3（参考 scroll.js） */',
    '  function snapEase(t) { var u = 1 - t; return 1 - u * u * u; }   /* easeOutCubic：起始就有速度，滚轮一触发立刻起步 */')
rep('''      window.scrollTo(0, from + (y - from) * snapEase(t));
      if (t < 1) requestAnimationFrame(step);''',
'''      window.scrollTo(0, from + (y - from) * snapEase(t));
      schedule();
      if (t < 1) requestAnimationFrame(step);''')

# 帧跟随提速：时间常数 1/15s ≈ 67ms → 1/32s ≈ 31ms
rep('    var k = 1 - Math.exp(-15 * dt);',
    '    var k = 1 - Math.exp(-32 * dt);')

p.write_text(s, encoding="utf-8")
print("rail 01-06 + faster snap start applied")
