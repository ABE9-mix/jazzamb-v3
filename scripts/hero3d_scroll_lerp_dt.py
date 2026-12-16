# -*- coding: utf-8 -*-
"""滚动相机：平滑改为与帧率无关（低帧率下也能在约 1 秒内到位）。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\web\hero3d-build\hero3d-entry.js")
s = p.read_text(encoding="utf-8")

old = """  let raf = 0;
  let running = false;
  let t0 = performance.now();
  let visible = true;

  function frame(now) {
    if (!running) return;
    const t = (now - t0) / 1000;
    scrollCur += (scrollTarget - scrollCur) * 0.06;
"""
new = """  let raf = 0;
  let running = false;
  let t0 = performance.now();
  let lastFrame = 0;
  let visible = true;

  function frame(now) {
    if (!running) return;
    const t = (now - t0) / 1000;
    const dt = lastFrame ? Math.min(0.12, (now - lastFrame) / 1000) : 0.016;
    lastFrame = now;
    /* 时间常数 ~0.29s：与帧率无关 */
    scrollCur += (scrollTarget - scrollCur) * (1 - Math.exp(-dt * 3.5));
"""
assert old in s
s = s.replace(old, new, 1)
p.write_text(s, encoding="utf-8")
print("time-based scroll lerp")
