# -*- coding: utf-8 -*-
"""回退 hero 海报排版方案 → 回到 12 列瑞士网格的干净版（保留试听 demo 的放大/左移/模型右移）。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

# 1) hero HTML 回退
i = s.find('<div class="hero-grid">')
j = s.find('  </section>', i)
assert i != -1 and j > i
old_hero = '''<div class="hero-grid">
        <h1>房间里<br>有一支<em>会听的乐队</em></h1>
        <p class="lede">
          Juke 是一台室内氛围音乐源。它不播放歌单，而是根据房间的光线、声音、有没有人，以及你随手弹下的几个音，
          持续生成一整套爵士乐——不重复、可调节、永不打断。
        </p>
        <div class="hero-actions">
          <a class="btn btn-primary" href="#download">下载体验版</a>
          <a class="btn btn-ghost" href="https://github.com/ABE9-mix/jazzamb-v3" target="_blank" rel="noopener">查看源码</a>
        </div>
        <div class="hero-meta">
          <span><b>72</b> 小节完整曲式</span>
          <span><b>5</b> 声部独立通道</span>
          <span><b>150s</b> 内可重新编曲</span>
        </div>
        <div class="hero-amp-label">
          <span class="k">Concept-01</span>
          <span class="t">自动合成器功放</span>
        </div>
      </div>
    </div>
  </section>'''
s = s[:i] + old_hero + s[j + len('  </section>'):]

# 2) 删掉追加的海报排版 CSS 段
m = s.find('/* ===== HERO 海报排版补丁（子 agent hero-type 提案） ===== */')
e = s.find('</style>', m)
assert m != -1 and e != -1
s = s[:m] + s[e:]

# 3) 恢复 1080 媒体查询里的 h1 42px
old = "    .sec-head{grid-template-columns:1fr;row-gap:18px;column-gap:0}"
new = "    .hero h1{font-size:42px}\n    .sec-head{grid-template-columns:1fr;row-gap:18px;column-gap:0}"
assert old in s and new not in s
s = s.replace(old, new, 1)

p.write_text(s, encoding="utf-8")
print("reverted poster typography to swiss-grid version; stage closing div restored")
