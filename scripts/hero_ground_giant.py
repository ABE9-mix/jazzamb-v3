# -*- coding: utf-8 -*-
"""01 副标题：移到 3D 画布下层（模型可压住）、铺满模型底到页面底、巨字横幅尺度、透视匹配。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")


def rep(old, new, count=1):
    global s
    assert old in s, "MISSING: " + old[:120]
    s = s.replace(old, new, count)


# 1) 从 scene-hero 里移除旧 hero-ground
i = s.find('<div class="hero-ground"')
j = s.find('</section>', i)
assert i != -1
old_ground = s[i:j]
# 找到 hero-ground 完整结束（两层 div 后）——从 i 到 </section> 之间只有 hero-ground 块 + 空白
block = s[s.rfind('\n', 0, i) + 1: j].rstrip()
assert 'hero-ground' in block and block.count('<div') == 2, block[:200]
s = s[:s.rfind('\n', 0, i) + 1] + s[j:]

# 2) 插入到 canvas 前（stage-view 里，z1）
canvas = '    <canvas id="ampCanvas" aria-hidden="true"></canvas>'
assert canvas in s
ground_html = '''    <div class="hero-ground" aria-label="作者 kenzakiABE9 · 项目 jazzamb-v3">
      <div class="hero-ground-in">
        <span class="hg-author">kenzakiABE9</span>
        <span class="hg-project">jazzamb-v3</span>
      </div>
    </div>

'''
s = s.replace(canvas, ground_html + canvas, 1)

# 3) 替换旧 CSS 块（从注释到 </style>）
k = s.find('/* 01 地面透视副标题')
e = s.find('</style>', k)
assert k != -1 and e != -1
new_css = '''/* 01 地面透视副标题：两行巨字铺满模型底部→页面底部的空间；位于 3D 画布下层，模型会压住它 */
#stageView > .hero-ground{
  position:absolute;left:0;right:0;bottom:0;height:62vh;z-index:1;
  display:flex;align-items:flex-end;justify-content:center;overflow:hidden;
  pointer-events:none;opacity:0;visibility:hidden;
  transition:opacity .35s var(--ease);
  --hg-scale:5.4;--hg-tilt:62deg;--hg-persp:620px;
}
#stage[data-scene="hero"] #stageView > .hero-ground{opacity:1;visibility:visible}
#stageView > .hero-ground .hero-ground-in{
  display:flex;flex-direction:column;align-items:center;gap:0;
  transform-origin:50% 100%;
  transform:perspective(var(--hg-persp)) rotateX(var(--hg-tilt)) scale(var(--hg-scale));
  white-space:nowrap;color:rgba(232,238,248,.30);
  text-shadow:0 0 22px rgba(0,0,0,.55);
}
#stageView > .hero-ground .hg-author,
#stageView > .hero-ground .hg-project{
  font-size:var(--fs-h2);line-height:.88;font-weight:800;letter-spacing:.02em;text-indent:.02em;text-transform:uppercase;
}
#stageView > .hero-ground .hg-project{color:rgba(232,163,61,.42)}

@media (max-width:680px){
  #stageView > .hero-ground{height:44vh;--hg-scale:2.2;--hg-tilt:60deg;--hg-persp:460px}
}
'''
s = s[:k] + new_css + s[e:]

# 4) hero 场景的底部渐变去掉（原为 hero-meta 可读性；现在底部是巨字，不能再压暗）
rep('''.scene-hero::before{
  background:linear-gradient(180deg,rgba(7,9,13,.9) 0%,rgba(7,9,13,.5) 22%,rgba(7,9,13,0) 46%,rgba(7,9,13,0) 74%,rgba(7,9,13,.86) 100%);
}''',
'''.scene-hero::before{
  background:linear-gradient(180deg,rgba(7,9,13,.9) 0%,rgba(7,9,13,.5) 22%,rgba(7,9,13,0) 46%);
}''')

p.write_text(s, encoding="utf-8")
print("ground subtitle moved under canvas, giant banner-scale")
