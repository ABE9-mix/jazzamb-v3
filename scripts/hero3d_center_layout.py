# -*- coding: utf-8 -*-
"""hero 3D 模型居中（与横幅中心对齐）：把 figure 移出 grid，绝对定位到横幅中心。"""
import re
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

# ---- 1. 把 figure 从 hero-grid 中提出来，放到 section 的子级 ----
i = s.find('<figure class="hero-amp" id="heroAmp">')
j = s.find("</figure>", i) + len("</figure>")
assert i != -1
figure = s[i:j]
# 删掉连同前面的空白
k = i
while k > 0 and s[k-1] in " \n":
    k -= 1
s = s[:k] + "\n" + s[j:]

anchor = '<div class="wrap hero-grid">'
assert anchor in s
s = s.replace(anchor, figure + "\n    " + anchor, 1)

# ---- 2. .hero-grid 单列（右侧原先排 figure 的列没了） ----
old_grid = ".hero-grid{display:grid;grid-template-columns:1.02fr .98fr;gap:88px;align-items:center;position:relative}"
new_grid = ".hero-grid{display:block;position:relative;z-index:3;max-width:640px}"
assert old_grid in s
s = s.replace(old_grid, new_grid, 1)

# ---- 3. hero-amp 绝对居中：中心 = 横幅两行文字的中心 ----
old_css = """  /* ===================== Hero 3D 功放 ===================== */
  .hero{position:relative;overflow:hidden}
  .hero-amp{position:relative;margin:0;width:100%;z-index:2}
  .hero-amp canvas{display:block;width:100%;height:auto;aspect-ratio:16/8.6}
  .hero-amp-poster{position:absolute;inset:0;width:100%;height:100%;object-fit:contain;pointer-events:none;transition:opacity .6s ease}
  .hero-amp.live .hero-amp-poster{opacity:0}
"""
new_css = """  /* ===================== Hero 3D 功放 ===================== */
  .hero{position:relative;overflow:hidden}
  /* 居中：left 50% + 横向居中；top = 横幅(::after) 两行文字的中线（top 26px + 1.04 × 字号） */
  .hero-amp{
    position:absolute;left:50%;z-index:2;margin:0;pointer-events:none;
    top:calc(26px + 1.04 * clamp(40px,13.4vw,232px));
    transform:translate(-50%,-50%);
    width:min(840px,74vw);
  }
  .hero-amp canvas{display:block;width:100%;height:auto;aspect-ratio:16/6.4}
  .hero-amp-poster{position:absolute;inset:0;width:100%;height:100%;object-fit:contain;pointer-events:none;transition:opacity .6s ease}
  .hero-amp.live .hero-amp-poster{opacity:0}
  @media(max-width:680px){
    .hero-amp{top:calc(20px + 1.04 * 13.4vw);width:94vw}
    .hero-amp canvas{aspect-ratio:16/7}
  }
"""
assert old_css in s
s = s.replace(old_css, new_css, 1)

# ---- 4. hero 顶部留白：让模型底边不压到标题 ----
s = s.replace(".hero{padding:380px 0 122px;position:relative;overflow:hidden}",
              ".hero{padding:400px 0 122px;position:relative;overflow:hidden}", 1)
s = s.replace(".hero{padding:120px 0 64px}", ".hero{padding:150px 0 64px}", 1)

p.write_text(s, encoding="utf-8")
print("layout centered; figure moved out of grid")
