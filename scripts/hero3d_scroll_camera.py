# -*- coding: utf-8 -*-
"""去掉鼠标响应：相机高度改为与页面滚动关联（滚过 hero 时俯视角抬升）。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\web\hero3d-build\hero3d-entry.js")
s = p.read_text(encoding="utf-8")

i = s.find("/* ---------------- 指针视差 ---------------- */")
j = s.find("  function kick()")
assert i != -1 and j > i

new_block = """/* ---------------- 滚动 → 相机高度（取代鼠标响应） ---------------- */
  let scrollTarget = 0, scrollCur = 0;
  const heroEl = canvas.closest('.hero');
  const ELEV_SCROLL = 12 * Math.PI / 180;   /* 滚过 hero，俯视角抬升 12° */
  function readScroll() {
    if (!heroEl) return;
    const r = heroEl.getBoundingClientRect();
    const span = Math.max(1, Math.min(r.height * 0.7, window.innerHeight));
    scrollTarget = Math.max(0, Math.min(1, -r.top / span));
  }
  window.addEventListener('scroll', readScroll, { passive: true });
  window.addEventListener('resize', readScroll);
  readScroll();

  /* ---------------- 主循环 ---------------- */
  let raf = 0;
  let running = false;
  let t0 = performance.now();
  let visible = true;

  function frame(now) {
    if (!running) return;
    const t = (now - t0) / 1000;
    scrollCur += (scrollTarget - scrollCur) * 0.06;

    if (model) {
      /* 相机高度随滚动升高（不再跟随鼠标），保留极小自摆 + 缓慢浮动 */
      const yaw = Math.sin(t * 0.30) * 0.012;
      const elev = ELEV + scrollCur * ELEV_SCROLL;
      camera.position.set(
        Math.sin(yaw) * Math.cos(elev) * baseDist,
        Math.sin(elev) * baseDist,
        Math.cos(yaw) * Math.cos(elev) * baseDist
      );
      camera.lookAt(0, 0, 0);
      pivot.position.y = Math.sin(t * 0.75) * 0.006;
      renderMask();
      composer.render();
    }
    raf = requestAnimationFrame(frame);
  }


"""
s = s[:i] + new_block + s[j:]

p.write_text(s, encoding="utf-8")
print("scroll camera wired; pointer handlers removed")
