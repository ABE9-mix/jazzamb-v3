# -*- coding: utf-8 -*-
"""统一图标为 SVG（J = 萨克斯两色）+ 删 hero 说明 + eyebrow 改横幅背景。

按正则定位，不依赖缩进。
"""
import re
from pathlib import Path

SAX = ('M4,2A1,1 0 0,0 3,3A1,1 0 0,0 4,4A3,3 0 0,1 7,7V8.66L7,15.5C7,19.1 9.9,22 13.5,22'
       'C17.1,22 20,19.1 20,15.5V13A1,1 0 0,0 21,12A1,1 0 0,0 20,11H14A1,1 0 0,0 13,12A1,1 0 0,0 14,13'
       'V15A1,1 0 0,1 13,16A1,1 0 0,1 12,15V11A1,1 0 0,0 13,10A1,1 0 0,0 12,9V8A1,1 0 0,0 13,7A1,1 0 0,0 12,6'
       'V5.5A3.5,3.5 0 0,0 8.5,2H4Z')
DISC = 'M12 1A11 11 0 1 1 12 23A11 11 0 1 1 12 1Z'

ICON = ('<svg viewBox="0 0 24 24" aria-hidden="true">'
        f'<path fill="currentColor" fill-opacity=".4" d="{DISC}"/>'
        f'<path fill="currentColor" transform="translate(24 0) scale(-1 1)" d="{SAX}"/>'
        '</svg>')

# ---------------------------------------------------------------- 1. 应用侧图标
for f in [Path(r"F:\Audio\jazzamb-v3\web\templates\player.html"),
          Path(r"F:\Audio\jazzamb-v3\docs\demo\index.html")]:
    s = f.read_text(encoding="utf-8")
    pat = re.compile(r'(<span class="brand-mark" aria-hidden="true">)\s*<svg.*?</svg>\s*(</span>)', re.S)
    new, n = pat.subn(lambda m: f"{m.group(1)}{ICON}{m.group(2)}", s, count=1)
    assert n == 1, f"{f.name}: brand-mark 未匹配"
    f.write_text(new, encoding="utf-8")
    print(f"{f.name}: 图标已换成 J = 萨克斯 SVG")

CSS_OLD = """.brand-mark{
  width:22px;height:22px;border-radius:var(--r-8);background:var(--md-primary);
  color:var(--md-on-primary);display:grid;place-items:center;flex:none;
  box-shadow:inset 0 1px 0 var(--md-rim-strong);
}"""
CSS_NEW = """.brand-mark{
  width:24px;height:24px;display:grid;place-items:center;flex:none;
  color:var(--md-primary);
}
.brand-mark svg{width:100%;height:100%;display:block}"""
for f in [Path(r"F:\Audio\jazzamb-v3\web\templates\components.css"),
          Path(r"F:\Audio\jazzamb-v3\docs\demo\components.css")]:
    s = f.read_text(encoding="utf-8")
    assert CSS_OLD in s, f"{f.name}: brand-mark CSS 未匹配"
    f.write_text(s.replace(CSS_OLD, CSS_NEW, 1), encoding="utf-8")
    print(f"{f.name}: brand-mark 样式已改")

# ---------------------------------------------------------------- 2/3. 发布页
p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

old_mark = '<span class="mark">J</span>'
assert old_mark in s, "nav mark"
s = s.replace(old_mark, f'<span class="mark" aria-hidden="true">{ICON}</span>', 1)

old_mark_css = (".mark{width:30px;height:30px;border-radius:9px;background:var(--accent);"
                "color:var(--mark-fg);display:grid;place-items:center;font-weight:600;font-size:16px}")
new_mark_css = (".mark{width:30px;height:30px;display:grid;place-items:center;flex:none;color:var(--accent)}\n"
                "  .mark svg{width:100%;height:100%;display:block}")
assert old_mark_css in s, "nav mark css"
s = s.replace(old_mark_css, new_mark_css, 1)

# 删 hero 图标下方说明
s, n = re.subn(r'\s*<div class="device-cap"><span>Juke · Material 两色图标</span>'
               r'<span>萨克斯 / 爵士</span></div>\n', "\n", s, count=1)
assert n == 1, "hero device-cap"
s = s.replace("  .hero-icon .device-cap{width:100%;gap:24px}\n", "")

# eyebrow → 横幅背景大字（伪元素，避免被当作正文做对比度检查）
old_eyebrow = re.search(r'\s*<div class="eyebrow">Indoor Ambient Jazz Engine</div>\n', s)
assert old_eyebrow, "hero eyebrow"
s = s[:old_eyebrow.start()] + "\n" + s[old_eyebrow.end():]

banner_css = """
  /* ---------- Hero 横幅背景大字（装饰性，低透明度） ---------- */
  .hero::after{
    content:"INDOOR AMBIENT JAZZ ENGINE";
    position:absolute;left:0;right:0;top:26px;z-index:0;
    font-size:clamp(56px,9.2vw,148px);font-weight:700;letter-spacing:.02em;line-height:1;
    white-space:nowrap;text-align:center;
    color:var(--text);opacity:.055;pointer-events:none;
  }
  @media(max-width:680px){
    .hero::after{top:14px;letter-spacing:.01em;opacity:.05}
  }
"""
k = s.find("</style>")
assert k != -1
s = s[:k] + banner_css + "\n" + s[k:]

p.write_text(s, encoding="utf-8")
print("发布页：导航图标 SVG / hero 说明已删 / eyebrow 改横幅背景")
