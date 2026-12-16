# -*- coding: utf-8 -*-
"""hero3d：滚动行程改为 sticky pin 距离（更长更慢）；滚过一半后文案淡出（--hp）。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\web\hero3d-build\hero3d-entry.js")
s = p.read_text(encoding="utf-8")

old = """  let scrollTarget = 0, scrollCur = 0;
  const heroEl = canvas.closest('.hero');
  const ELEV_SCROLL = 12 * Math.PI / 180;   /* 滚过 hero，俯视角抬升 12° */
  function readScroll() {
    if (!heroEl) return;
    const r = heroEl.getBoundingClientRect();
    const span = Math.max(1, Math.min(window.innerHeight * 0.4, r.height * 0.4));
    scrollTarget = Math.max(0, Math.min(1, -r.top / span));
  }"""
new = """  let scrollTarget = 0, scrollCur = 0, hpShown = -1;
  const heroEl = canvas.closest('.hero');
  const ELEV_SCROLL = 14 * Math.PI / 180;   /* 滚完 hero 的 sticky 行程，俯视角抬升 14° */
  function readScroll() {
    if (!heroEl) return;
    const r = heroEl.getBoundingClientRect();
    /* hero 高 210vh、stage 为 sticky (100vh−76px)：行程 = hero 高 − stage 高 */
    const pin = Math.max(1, r.height - (window.innerHeight - 76));
    scrollTarget = Math.max(0, Math.min(1, -r.top / pin));
  }"""
assert old in s
s = s.replace(old, new, 1)

old2 = """    scrollCur += (scrollTarget - scrollCur) * (1 - Math.exp(-dt * 3.5));

    if (model) {"""
new2 = """    scrollCur += (scrollTarget - scrollCur) * (1 - Math.exp(-dt * 3.5));
    if (heroEl && Math.abs(scrollCur - hpShown) > 0.002) {
      hpShown = scrollCur;
      heroEl.style.setProperty('--hp', scrollCur.toFixed(3));
    }

    if (model) {"""
assert old2 in s
s = s.replace(old2, new2, 1)

p.write_text(s, encoding="utf-8")
print("hero3d scroll pin + hp var done")
