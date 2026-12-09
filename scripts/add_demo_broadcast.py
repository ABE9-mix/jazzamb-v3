# -*- coding: utf-8 -*-
"""demo 向父页面广播频谱，让 hero 点云跟随演示里的音乐。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\demo\mock.js")
s = p.read_text(encoding="utf-8")

anchor = "  /* 调试 / 验收用：window.__jcMock */"
assert anchor in s, "anchor"

emit = '''    /* 向父页面（发布页）广播频谱，让 hero 点云能跟随演示里正在播的音乐 */
    (function broadcastToParent() {
      if (window.parent === window) return;
      let last = 0;
      function tick() {
        const now = performance.now();
        if (now - last >= 33) {
          last = now;
          const playing = !!(audioEl && !audioEl.paused && !audioEl.ended);
          const vals = new Array(spec.bands);
          let sum = 0;
          for (let i = 0; i < spec.bands; i++) {
            vals[i] = Math.round(spec.values[i] * 1000) / 1000;
            sum += vals[i];
          }
          try {
            window.parent.postMessage({
              type: 'juke-audio',
              bands: vals,
              level: spec.bands ? sum / spec.bands : 0,
              playing: playing
            }, '*');
          } catch (e) { /* 忽略 */ }
        }
        requestAnimationFrame(tick);
      }
      requestAnimationFrame(tick);
    })();

''' + anchor

s = s.replace(anchor, emit, 1)
p.write_text(s, encoding="utf-8")
print("mock.js: parent broadcaster added")
