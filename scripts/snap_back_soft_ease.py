# -*- coding: utf-8 -*-
"""04 → 03 回退吸附：改用 easeInOutCubic（缓入缓出）+ 1.45x 时长，避免生硬。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

old_ease = "  function snapEase(t) { var u = 1 - t; return 1 - u * u * u; }   /* easeOutCubic：起始就有速度，滚轮一触发立刻起步 */"
new_ease = """  function snapEase(t) { var u = 1 - t; return 1 - u * u * u; }   /* easeOutCubic：起始就有速度，滚轮一触发立刻起步 */
  function snapEaseInOut(t) { return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2; }   /* easeInOutCubic：两头缓、中间快（04 回 03 用） */"""
assert old_ease in s, "ease"
s = s.replace(old_ease, new_ease, 1)

old_j = """  function snapJump(target) {
    snapToY(stage.offsetTop + getRange() * target);
  }
  function snapToY(yRaw) {
    var y = Math.round(yRaw);
    var from = window.scrollY;
    var dist = Math.abs(y - from);
    if (dist < 1) return;
    snapAnimId++;
    var myId = snapAnimId;
    if (reduceMotion) { window.scrollTo(0, y); return; }
    /* 参考 scroll.js：一屏 860ms，smoothstep；这里按距离折算，距离越长时间越久 */
    var dur = Math.max(520, Math.min(1600, 860 * dist / Math.max(1, window.innerHeight)));
    var t0 = performance.now();
    wheelLockUntil = t0 + dur + 220;
    function step(now) {
      if (myId !== snapAnimId) return;
      var t = Math.min(1, (now - t0) / dur);
      window.scrollTo(0, from + (y - from) * snapEase(t));
      schedule();
      if (t < 1) requestAnimationFrame(step);
      else { window.scrollTo(0, y); wheelLockUntil = performance.now() + 120; }
    }
    requestAnimationFrame(step);
  }"""
new_j = """  function snapJump(target, opts) {
    snapToY(stage.offsetTop + getRange() * target, opts);
  }
  function snapToY(yRaw, opts) {
    var y = Math.round(yRaw);
    var from = window.scrollY;
    var dist = Math.abs(y - from);
    if (dist < 1) return;
    snapAnimId++;
    var myId = snapAnimId;
    if (reduceMotion) { window.scrollTo(0, y); return; }
    var easeFn = (opts && opts.ease) || snapEase;
    var durScale = (opts && opts.durScale) || 1;
    /* 参考 scroll.js：一屏 860ms；按距离折算，距离越长时间越久；opts 可换缓动与时长倍率 */
    var dur = Math.max(520, Math.min(2000, 860 * dist / Math.max(1, window.innerHeight)));
    dur = Math.min(2600, dur * durScale);
    var t0 = performance.now();
    wheelLockUntil = t0 + dur + 220;
    function step(now) {
      if (myId !== snapAnimId) return;
      var t = Math.min(1, (now - t0) / dur);
      window.scrollTo(0, from + (y - from) * easeFn(t));
      schedule();
      if (t < 1) requestAnimationFrame(step);
      else { window.scrollTo(0, y); wheelLockUntil = performance.now() + 120; }
    }
    requestAnimationFrame(step);
  }"""
assert old_j in s, "jump"
s = s.replace(old_j, new_j, 1)

old_t = """    wheelAcc = 0;
    if (target !== null) snapJump(target);
    return true;"""
new_t = """    wheelAcc = 0;
    if (target !== null) {
      /* 从 04（或更后）回到 03：p 被 clamp 在 1，用缓入缓出 + 更长时长，避免生硬 */
      var softBack = dir < 0 && p >= 0.999;
      snapJump(target, softBack ? { ease: snapEaseInOut, durScale: 1.45 } : null);
    }
    return true;"""
assert old_t in s, "target"
s = s.replace(old_t, new_t, 1)

p.write_text(s, encoding="utf-8")
print("up snap uses easeInOutCubic + 1.45x duration")
