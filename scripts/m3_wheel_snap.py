# -*- coding: utf-8 -*-
"""给 01–03 的 3D 舞台加滚轮吸附：滚轮只停在场景锚点（hero / 02 / 03），不停在镜头中间帧。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

anchor = """  window.addEventListener("scroll", schedule, { passive: true });
  window.addEventListener("resize", schedule, { passive: true });
  window.addEventListener("load", schedule);
  document.addEventListener("visibilitychange", function () { if (!document.hidden) schedule(); });
"""
assert anchor in s

snap = anchor + """
  /* ---------- 滚轮吸附：01–03 只在场景锚点停下（01 封面 / 02 理念 / 03 试听），不留在镜头中间帧 ---------- */
  var SNAP_ANCHORS = [0, 0.46, 0.92];
  var SNAP_RELEASE_P = 0.84;      /* 进入 03 定格后继续向下滚，交还原生滚动去 04+ */
  var wheelLockUntil = 0, wheelAcc = 0, wheelLastTs = 0, wheelGestureUsed = false, wheelGapTimer = 0, lastScrollTs = 0;

  window.addEventListener("scroll", function () { lastScrollTs = performance.now(); }, { passive: true });

  function snapStageP() {
    var rect = stage.getBoundingClientRect();
    return clamp(-rect.top / getRange(), 0, 1);
  }
  function stageOnScreen() {
    var rect = stage.getBoundingClientRect();
    return rect.top < window.innerHeight && rect.bottom > 0;
  }
  function snapJump(target) {
    var y = stage.offsetTop + getRange() * target;
    window.scrollTo({ top: Math.round(y), behavior: reduceMotion ? "auto" : "smooth" });
    wheelLockUntil = performance.now() + 700;
  }
  /* 返回 true = 这次滚轮被舞台吃掉（要 preventDefault）；false = 交还原生滚动 */
  function interceptWheel(deltaY, deltaMode, ctrlKey) {
    if (ctrlKey || !deltaY) return false;
    if (!stageOnScreen()) return false;
    var p = snapStageP();
    var dir = deltaY > 0 ? 1 : -1;
    if (dir < 0 && p <= 0.001) return false;           /* 已在 01，向上滚回顶部 */
    if (dir > 0 && p >= SNAP_RELEASE_P) return false;   /* 03 定格里向下：交还给 04+ */
    var now = performance.now();
    clearTimeout(wheelGapTimer);
    wheelGapTimer = setTimeout(function () { wheelGestureUsed = false; wheelAcc = 0; }, 160);
    if (wheelGestureUsed || now < wheelLockUntil || now - lastScrollTs < 140) return true;
    if (now - wheelLastTs > 160) wheelAcc = 0;
    wheelLastTs = now;
    var px = deltaY * (deltaMode === 1 ? 40 : (deltaMode === 2 ? window.innerHeight : 1));
    wheelAcc += px;
    if (Math.abs(wheelAcc) < 24) return true;
    wheelGestureUsed = true;
    var target = null, i;
    if (dir > 0) {
      for (i = 0; i < SNAP_ANCHORS.length; i++) { if (SNAP_ANCHORS[i] > p + 0.02) { target = SNAP_ANCHORS[i]; break; } }
    } else {
      for (i = SNAP_ANCHORS.length - 1; i >= 0; i--) { if (SNAP_ANCHORS[i] < p - 0.02) { target = SNAP_ANCHORS[i]; break; } }
      if (target === null) target = 0;
    }
    wheelAcc = 0;
    if (target !== null) snapJump(target);
    return true;
  }

  window.addEventListener("wheel", function (e) {
    if (interceptWheel(e.deltaY, e.deltaMode, e.ctrlKey)) e.preventDefault();
  }, { passive: false });
"""
s = s.replace(anchor, snap, 1)

old_iframe = """      doc.addEventListener("wheel", function (ev) {
        if (ev.ctrlKey) return;
        var unit = ev.deltaMode === 1 ? 40 : (ev.deltaMode === 2 ? window.innerHeight : 1);
        window.scrollBy(0, ev.deltaY * unit);
        ev.preventDefault();
      }, { passive: false });"""
new_iframe = """      doc.addEventListener("wheel", function (ev) {
        if (ev.ctrlKey) return;
        if (interceptWheel(ev.deltaY, ev.deltaMode, ev.ctrlKey)) { ev.preventDefault(); return; }
        var unit = ev.deltaMode === 1 ? 40 : (ev.deltaMode === 2 ? window.innerHeight : 1);
        window.scrollBy(0, ev.deltaY * unit);
        ev.preventDefault();
      }, { passive: false });"""
assert old_iframe in s
s = s.replace(old_iframe, new_iframe, 1)

p.write_text(s, encoding="utf-8")
print("wheel snap added for stage 01-03")
