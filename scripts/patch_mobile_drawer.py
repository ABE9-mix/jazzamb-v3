# -*- coding: utf-8 -*-
"""移动端：抽屉分区（旋律/律动/姿态/连接）+ Web Audio 即时发声。"""
import io
import re

p = r"F:\Audio\jazzamb-v3\web\templates\mobile.html"
s = io.open(p, encoding="utf-8").read()

# 1) CSS
css = '''
  /* ---------- 抽屉分区 ---------- */
  .tabbar{position:fixed;left:0;right:0;bottom:0;display:flex;background:var(--surface);
    border-top:1px solid var(--line);z-index:60;padding-bottom:env(safe-area-inset-bottom)}
  .tabbar button{flex:1;height:54px;border:none;background:none;font:inherit;font-size:13px;
    color:var(--muted);display:flex;flex-direction:column;align-items:center;justify-content:center;gap:2px}
  .tabbar button.active{color:var(--accent);font-weight:700}
  .tab-panel{display:none!important}
  .tab-panel.active{display:block!important}
  body{padding-bottom:64px}
  .log-card{display:none!important}
'''
idx = s.rfind("</style>")
assert idx > 0
s = s[:idx] + css + s[idx:]

# 2) 给 section 加 tab-panel + data-tab
s = s.replace('<section class="card status-card" aria-label="连接状态">',
              '<section class="card status-card tab-panel" data-tab="status" aria-label="连接状态">', 1)
s = s.replace('<section class="card melody-card" aria-labelledby="melodyTitle">',
              '<section class="card melody-card tab-panel active" data-tab="melody" aria-labelledby="melodyTitle">', 1)
s = s.replace('<section class="card sensor-card" aria-labelledby="sensorTitle">',
              '<section class="card sensor-card tab-panel" data-tab="sensor" aria-labelledby="sensorTitle">', 1)
s = s.replace('<section class="card rhythm-card" aria-labelledby="rhythmTitle">',
              '<section class="card rhythm-card tab-panel" data-tab="rhythm" aria-labelledby="rhythmTitle">', 1)

# 3) tabbar HTML（在 </main> 后）
tabbar = '''
<nav class="tabbar" aria-label="功能分区">
  <button type="button" class="active" data-tab="melody">旋律</button>
  <button type="button" data-tab="rhythm">律动</button>
  <button type="button" data-tab="sensor">姿态</button>
  <button type="button" data-tab="status">连接</button>
</nav>
'''
s = s.replace("</main>", "</main>\n" + tabbar, 1)

# 4) JS：tab 切换 + Web Audio 即时发声
js = '''
  /* ---------- 抽屉切换 ---------- */
  document.querySelectorAll(".tabbar button").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tabbar button").forEach((b) => b.classList.toggle("active", b === btn));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.dataset.tab === btn.dataset.tab));
    });
  });

  /* ---------- Web Audio 即时发声 ---------- */
  let previewCtx = null;
  function playPreviewNote(note, velocity) {
    try {
      if (!previewCtx) previewCtx = new (window.AudioContext || window.webkitAudioContext)();
      if (previewCtx.state === "suspended") previewCtx.resume();
      const freq = 440 * Math.pow(2, (note - 69) / 12);
      const now = previewCtx.currentTime;
      const osc = previewCtx.createOscillator();
      const gain = previewCtx.createGain();
      osc.type = "triangle";
      osc.frequency.value = freq;
      gain.gain.setValueAtTime(0.0001, now);
      gain.gain.exponentialRampToValueAtTime(Math.max(0.05, (velocity / 127) * 0.28), now + 0.008);
      gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.45);
      osc.connect(gain);
      gain.connect(previewCtx.destination);
      osc.start(now);
      osc.stop(now + 0.5);
    } catch (e) { /* AudioContext 不可用则静默 */ }
  }
'''
# 插在 </script> 前
idx2 = s.rfind("</script>")
assert idx2 > 0
s = s[:idx2] + js + s[idx2:]

# 5) pressKey 里调用 playPreviewNote（在 element.classList.add("active") 后）
s = s.replace('element.classList.add("active");\n    $("velChip").innerHTML = `力度 <strong>${velocity}</strong>`;',
              'element.classList.add("active");\n    playPreviewNote(note, velocity);\n    $("velChip").innerHTML = `力度 <strong>${velocity}</strong>`;', 1)

io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("drawer + preview audio applied")
