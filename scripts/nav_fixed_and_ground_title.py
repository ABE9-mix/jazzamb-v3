# -*- coding: utf-8 -*-
"""顶栏改全页固定；01 去掉右下三个参数胶囊，改为地面透视副标题（两行）；导航高亮跟随 01–06。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")


def rep(old, new, count=1):
    global s
    assert old in s, "MISSING: " + old[:120]
    s = s.replace(old, new, count)


# ---------------- 1) 顶栏移出 stage-view，放到全页（rail 前）
nav_start = s.find('<header class="stage-nav">')
nav_end = s.find('</header>', nav_start) + len('</header>')
assert nav_start != -1 and nav_end > nav_start
nav_html = s[nav_start:nav_end]
# 去掉它前面缩进(4 空格)？保留内容即可
s = s[:nav_start] + s[nav_end:]
# 清理遗留空行
s = s.replace('      \n\n    <div class="stage-status"', '    <div class="stage-status"', 1)

# 插入到 rail 前
rail_anchor = '<aside class="stage-rail" aria-label="章节导航">'
assert rail_anchor in s
s = s.replace(rail_anchor, nav_html + "\n\n" + rail_anchor, 1)

# ---------------- 2) 顶栏 CSS：fixed 全页 + 更稳底色
old_nav_css = '''.stage-nav{
  position:absolute;top:0;left:0;right:0;z-index:40;height:80px;pointer-events:none;
  background:linear-gradient(180deg,rgba(7,9,13,.95) 0%,rgba(7,9,13,.74) 52%,rgba(7,9,13,0) 100%);
}'''
new_nav_css = '''.stage-nav{
  position:fixed;top:0;left:0;right:0;z-index:60;height:80px;pointer-events:none;
  background:linear-gradient(180deg,rgba(7,9,13,.96) 0%,rgba(7,9,13,.84) 58%,rgba(7,9,13,.42) 100%);
  -webkit-backdrop-filter:blur(8px);backdrop-filter:blur(8px);
}'''
rep(old_nav_css, new_nav_css)

# ---------------- 3) 01：去 hero-meta；加地面透视副标题
old_hero_bottom = '''        <div class="hero-bottom">
          <ul class="hero-meta" aria-label="核心参数">
            <li><b>72</b> 小节完整曲式</li>
            <li><b>5</b> 声部独立通道</li>
            <li><b>150s</b> 内可重新编曲</li>
          </ul>
        </div>
'''
rep(old_hero_bottom, "")
# 在 scene-hero 的 </section> 之前插入 hero-ground（scene-shell 之后）
hero_end = s.find('</section>', s.find('<section class="scene scene-hero"'))
assert hero_end != -1
ground_html = '''
      <div class="hero-ground" aria-label="作者 kenzakiABE9 · 项目 jazzamb-v3">
        <div class="hero-ground-in">
          <span class="hg-author">kenzakiABE9</span>
          <span class="hg-project">jazzamb-v3</span>
        </div>
      </div>
    '''
s = s[:hero_end] + ground_html + s[hero_end:]

# CSS
css_add = '''
/* 01 地面透视副标题：两行（作者 / 项目名），低透明度、只在 01 场景里（随 scene-hero 显隐） */
.scene-hero .hero-ground{
  position:absolute;left:50%;bottom:34px;transform:translateX(-50%);z-index:4;
  pointer-events:none;text-align:center;white-space:nowrap;
}
.scene-hero .hero-ground-in{
  display:flex;flex-direction:column;align-items:center;gap:4px;
  transform:perspective(560px) rotateX(60deg);transform-origin:50% 100%;
  color:rgba(232,238,248,.46);
  text-shadow:0 0 18px rgba(0,0,0,.7);
}
.scene-hero .hero-ground .hg-author{
  font-size:20px;line-height:1.2;font-weight:600;letter-spacing:.26em;text-transform:uppercase;
}
.scene-hero .hero-ground .hg-project{
  font-family:var(--mono,ui-monospace,monospace);font-size:13px;line-height:1.3;letter-spacing:.34em;text-transform:uppercase;
  color:rgba(232,163,61,.58);
}
'''
idx = s.rfind('</style>')
s = s[:idx] + css_add + s[idx:]

# ---------------- 4) JS：navItems 全局查询；nav active 跟着 updateRail 的 key 走
rep('  var navItems = Array.prototype.slice.call(stage.querySelectorAll(".nav-links a[data-goto]"));',
    '  var navItems = Array.prototype.slice.call(document.querySelectorAll(".nav-links a[data-goto]"));')

rep('''    navItems.forEach(function (el) {
      el.classList.toggle("is-active", el.getAttribute("data-goto") === name);
    });
    if (name === "listen" && !demoThemeSent) sendDemoTheme();''',
'''    if (name === "listen" && !demoThemeSent) sendDemoTheme();''')

rep('''    if (key !== railActiveKey) {
      railActiveKey = key;
      railItems.forEach(function (el) { el.classList.toggle("is-on", el.getAttribute("data-rail") === key); });
    }''',
'''    if (key !== railActiveKey) {
      railActiveKey = key;
      railItems.forEach(function (el) { el.classList.toggle("is-on", el.getAttribute("data-rail") === key); });
      navItems.forEach(function (el) { el.classList.toggle("is-active", el.getAttribute("data-goto") === key); });
    }''')

p.write_text(s, encoding="utf-8")
print("nav fixed full-page; hero meta removed; ground subtitle added")
