# -*- coding: utf-8 -*-
"""移动端 v5：MIDI 全屏 + 右侧 64px 侧栏（状态/切换/确认/清空/参数）。"""
import io

p = r"F:\Audio\jazzamb-v3\web\templates\mobile.html"
s = io.open(p, encoding="utf-8").read()

css = '''
  /* ---------- 移动端 v5：全屏键盘 + 64px 侧栏 ---------- */
  .side-rail{width:64px!important}
  .side-rail .rail-btn{width:64px!important;min-height:48px!important;font-size:20px!important}
  .side-rail .rail-dot{width:12px!important;height:12px!important}
  body{padding-right:64px!important}
  .card{padding:8px 72px 8px 8px!important}
  .melody-card .toolbar{display:none!important}
  .melody-card .stats-row{display:none!important}
  .rail-label{font-size:10px;color:var(--muted);text-align:center;line-height:1.2}
  @media (orientation:portrait){
    .piano{height:calc(100vw - 72px)!important}
  }
'''
idx = s.rfind("</style>")
assert idx > 0
s = s[:idx] + css + s[idx:]

# 侧栏加：力度/量化显示、清空
old_rail = '''<div class="side-rail" id="sideRail">
  <span class="rail-dot" id="railDot" title="连接状态"></span>
  <button class="rail-btn" id="railMenu" type="button" aria-label="功能菜单">☰</button>
  <button class="rail-btn commit" id="railCommit" type="button" aria-label="确认动机">✓</button>
</div>'''
new_rail = '''<div class="side-rail" id="sideRail">
  <span class="rail-dot" id="railDot" title="连接状态"></span>
  <button class="rail-btn" id="railMenu" type="button" aria-label="功能菜单">☰</button>
  <button class="rail-btn commit" id="railCommit" type="button" aria-label="确认动机">✓</button>
  <button class="rail-btn" id="railClear" type="button" aria-label="清空">⌫</button>
  <div class="rail-label">力度<br><b id="railVel">96</b></div>
  <div class="rail-label">量化<br><b>1/16</b></div>
</div>'''
assert old_rail in s
s = s.replace(old_rail, new_rail, 1)

# JS：清空 + 力度显示同步
js = '''
  /* ---------- 侧栏：清空 + 力度显示 ---------- */
  (function () {
    const clearBtn = document.getElementById("railClear");
    if (clearBtn) clearBtn.addEventListener("click", () => {
      const inner = document.getElementById("clearMelody");
      if (inner) inner.click();
    });
    const velChip = document.getElementById("velChip");
    const railVel = document.getElementById("railVel");
    if (velChip && railVel) {
      const sync = () => {
        const m = velChip.textContent.match(/(\\d+)/);
        if (m) railVel.textContent = m[1];
      };
      new MutationObserver(sync).observe(velChip, { childList: true, subtree: true, characterData: true });
      sync();
    }
  })();
'''
idx2 = s.rfind("</script>")
assert idx2 > 0
s = s[:idx2] + js + s[idx2:]

io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("mobile v5 applied")
