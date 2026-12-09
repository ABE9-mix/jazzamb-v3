# -*- coding: utf-8 -*-
"""给发布页换新样式（深浅色 + 低密度 + MiSans 300 字重）。"""
from pathlib import Path

ROOT = Path(r"F:\Audio\jazzamb-v3\docs")
html = ROOT / "index.html"
css = (ROOT / "_new_style.css").read_text(encoding="utf-8")

s = html.read_text(encoding="utf-8")

# 1) 替换 <style> ... </style>
i = s.find("<style>")
j = s.find("</style>")
assert i != -1 and j != -1 and j > i
s = s[: i + len("<style>")] + "\n" + css + "\n" + s[j:]

# 2) 头部提前应用主题（避免闪白）
init = '''<script>
  (function () {
    try {
      var saved = localStorage.getItem("juke-theme");
      var prefersLight = window.matchMedia("(prefers-color-scheme: light)").matches;
      document.documentElement.dataset.theme = saved || (prefersLight ? "light" : "dark");
    } catch (e) {
      document.documentElement.dataset.theme = "dark";
    }
  })();
</script>
'''
if "juke-theme" not in s:
    anchor = '<meta name="description"'
    k = s.find(anchor)
    s = s[:k] + init + s[k:]

# 3) 导航加主题切换按钮
old_nav = '<a class="nav-cta" href="#download">体验版下载</a>'
new_nav = '''<div class="nav-right">
      <button class="theme-toggle" id="themeToggle" type="button" aria-label="切换深浅色" title="切换深浅色">
        <svg class="icon-sun" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round">
          <circle cx="12" cy="12" r="4.2"/><path d="M12 2.5v2.2M12 19.3v2.2M2.5 12h2.2M19.3 12h2.2M5.2 5.2l1.6 1.6M17.2 17.2l1.6 1.6M18.8 5.2l-1.6 1.6M6.8 17.2l-1.6 1.6"/>
        </svg>
        <svg class="icon-moon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round">
          <path d="M20 14.5A8.2 8.2 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5z"/>
        </svg>
      </button>
      <a class="nav-cta" href="#download">体验版下载</a>
    </div>'''
assert old_nav in s
s = s.replace(old_nav, new_nav, 1)

# 4) 主题切换脚本
theme_js = '''<script>
/* ---------- 深浅色切换 ---------- */
(function () {
  const root = document.documentElement;
  const btn = document.getElementById("themeToggle");
  if (!btn) return;
  function sync() {
    const dark = root.dataset.theme !== "light";
    btn.setAttribute("aria-label", dark ? "切换为浅色" : "切换为深色");
    btn.setAttribute("title", dark ? "切换为浅色" : "切换为深色");
  }
  sync();
  btn.addEventListener("click", function () {
    const next = root.dataset.theme === "light" ? "dark" : "light";
    root.dataset.theme = next;
    try { localStorage.setItem("juke-theme", next); } catch (e) {}
    sync();
  });
})();
</script>
'''
if "切换为浅色" not in s:
    s = s.replace("</body>", theme_js + "</body>", 1)

html.write_text(s, encoding="utf-8")
print("index.html 已换新样式")

# 删除临时 css
(ROOT / "_new_style.css").unlink(missing_ok=True)
