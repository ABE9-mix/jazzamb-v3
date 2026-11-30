# -*- coding: utf-8 -*-
"""移动端 v3：去品牌标题、FAB 悬浮菜单替代抽屉、竖屏 MIDI 键盘旋转 90°。"""
import io

p = r"F:\Audio\jazzamb-v3\web\templates\mobile.html"
s = io.open(p, encoding="utf-8").read()

css = '''
  /* ---------- 移动端 v3：FAB + 键盘旋转 ---------- */
  .brand{display:none!important}
  .topbar{min-height:0!important;padding:2px 8px!important}
  .topbar .icon-btn{display:none!important}
  .tabbar{display:none!important}
  .fab{position:fixed;right:14px;bottom:calc(14px + env(safe-area-inset-bottom));width:52px;height:52px;
    border-radius:50%;background:var(--accent);color:#fff;z-index:90;border:none;
    box-shadow:0 4px 16px rgba(0,0,0,.35);font-size:22px;line-height:1}
  .fab-menu{position:fixed;right:14px;bottom:calc(76px + env(safe-area-inset-bottom));display:none;
    flex-direction:column;gap:6px;z-index:90}
  .fab-menu.open{display:flex}
  .fab-menu button{background:var(--surface);border:1px solid var(--line);border-radius:10px;
    padding:9px 16px;font:inherit;font-size:14px;color:var(--text);box-shadow:var(--shadow);min-height:44px}
  body{padding-bottom:0!important}
  @media (orientation:portrait){
    .piano-scroll{position:relative;width:100%;height:calc(100dvh - 88px);overflow:hidden;padding:0}
    .piano{position:absolute;top:50%;left:50%;transform:translate(-50%,-50%) rotate(90deg);
      width:calc(100dvh - 88px);height:calc(100vw - 12px);min-width:0}
  }
'''
idx = s.rfind("</style>")
assert idx > 0
s = s[:idx] + css + s[idx:]

# FAB HTML（替换 tabbar）
fab = '''
<button class="fab" id="fab" type="button" aria-label="功能菜单">☰</button>
<div class="fab-menu" id="fabMenu">
  <button type="button" data-tab="melody">旋律</button>
  <button type="button" data-tab="rhythm">律动</button>
  <button type="button" data-tab="sensor">姿态</button>
  <button type="button" data-tab="status">连接</button>
</div>
'''
s = s.replace('<nav class="tabbar" aria-label="功能分区">', '<nav class="tabbar" aria-label="功能分区" style="display:none">', 1)
# 在 </main> 后插入 FAB（若已有 tabbar，替换其后的位置）
s = s.replace("</main>", "</main>\n" + fab, 1)

# FAB JS（追加到 </script> 前）
js = '''
  /* ---------- FAB 菜单 ---------- */
  (function () {
    const fab = document.getElementById("fab");
    const menu = document.getElementById("fabMenu");
    if (!fab || !menu) return;
    fab.addEventListener("click", () => menu.classList.toggle("open"));
    menu.querySelectorAll("button").forEach((btn) => {
      btn.addEventListener("click", () => {
        menu.classList.remove("open");
        document.querySelectorAll(".tab-panel").forEach((p) =>
          p.classList.toggle("active", p.dataset.tab === btn.dataset.tab));
      });
    });
  })();
'''
idx2 = s.rfind("</script>")
assert idx2 > 0
s = s[:idx2] + js + s[idx2:]

io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("mobile v3 applied")
