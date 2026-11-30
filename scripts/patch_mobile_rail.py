# -*- coding: utf-8 -*-
"""移动端 v4：去外框全屏 + 右侧 30px 竖条（状态/FAB/确认）+ 四页统一。"""
import io

p = r"F:\Audio\jazzamb-v3\web\templates\mobile.html"
s = io.open(p, encoding="utf-8").read()

css = '''
  /* ---------- 移动端 v4：全屏 + 右侧 30px 竖条 ---------- */
  .card{border:none!important;box-shadow:none!important;border-radius:0!important;
    padding:8px 38px 8px 8px!important;background:transparent!important}
  .piano-scroll{border-radius:0!important;box-shadow:none!important;padding:0!important}
  .piano{border-radius:0!important;box-shadow:none!important}
  .side-rail{position:fixed;right:0;top:0;bottom:0;width:30px;z-index:95;
    display:flex;flex-direction:column;align-items:center;justify-content:center;gap:12px;
    background:var(--surface);border-left:1px solid var(--line)}
  .side-rail .rail-dot{width:10px;height:10px;border-radius:50%;background:#c9a227;flex:none}
  .side-rail .rail-dot.on{background:#3f8f68}
  .side-rail .rail-btn{width:30px;min-height:44px;border:none;background:none;font-size:18px;
    color:var(--text);display:flex;align-items:center;justify-content:center;padding:0}
  .side-rail .rail-btn.commit{color:var(--accent);font-weight:700}
  .fab,.fab-menu{display:none!important}
  body{padding-right:30px!important}
  @media (orientation:portrait){
    .piano-scroll{height:calc(100dvh - 16px)!important}
    .piano{width:calc(100dvh - 16px)!important;height:calc(100vw - 46px)!important}
  }
'''
idx = s.rfind("</style>")
assert idx > 0
s = s[:idx] + css + s[idx:]

# 右侧竖条 HTML
rail = '''
<div class="side-rail" id="sideRail">
  <span class="rail-dot" id="railDot" title="连接状态"></span>
  <button class="rail-btn" id="railMenu" type="button" aria-label="功能菜单">☰</button>
  <button class="rail-btn commit" id="railCommit" type="button" aria-label="确认动机">✓</button>
</div>
'''
s = s.replace("</body>", rail + "</body>", 1)

# JS：竖条菜单循环切换四个页面 + 确认按钮
js = '''
  /* ---------- 右侧竖条：菜单循环 + 确认 ---------- */
  (function () {
    const tabs = ["melody", "rhythm", "sensor", "status"];
    let idx = 0;
    const menuBtn = document.getElementById("railMenu");
    const commitBtn = document.getElementById("railCommit");
    const dot = document.getElementById("railDot");
    function showTab(name) {
      document.querySelectorAll(".tab-panel").forEach((p) =>
        p.classList.toggle("active", p.dataset.tab === name));
    }
    if (menuBtn) menuBtn.addEventListener("click", () => {
      idx = (idx + 1) % tabs.length;
      showTab(tabs[idx]);
    });
    if (commitBtn) commitBtn.addEventListener("click", () => {
      try {
        send({ type: "commit", target: tabs[idx], ts: Date.now() });
        commitBtn.textContent = "✓";
      } catch (e) {}
    });
    // 状态点同步连接状态
    const connPill = document.getElementById("connPill");
    if (dot && connPill) {
      const obs = new MutationObserver(() => {
        dot.classList.toggle("on", connPill.textContent.includes("已连接"));
      });
      obs.observe(connPill, { childList: true, subtree: true, characterData: true });
      dot.classList.toggle("on", connPill.textContent.includes("已连接"));
    }
  })();
'''
idx2 = s.rfind("</script>")
assert idx2 > 0
s = s[:idx2] + js + s[idx2:]

io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("mobile v4 applied")
