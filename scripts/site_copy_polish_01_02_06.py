# -*- coding: utf-8 -*-
"""01 eyebrow 只留 01；02 说明点去线去序号纯文本；06 去掉三个描边文档按钮；查看源码胶囊与下载完整版统一。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

# A) 01 封面 eyebrow：仅保留 01 徽标
old = '''            <p class="eyebrow hero-kicker">
              <span class="eyebrow-badge">01</span><span>封面</span><span class="eyebrow-chip">Automatic Band Jazz</span>
            </p>'''
new = '''            <p class="eyebrow hero-kicker">
              <span class="eyebrow-badge">01</span>
            </p>'''
assert old in s, "A"
s = s.replace(old, new, 1)

# B) 02 说明点：去掉序号 span
import re
cn = s.count('<span class="pillar-num">')
assert cn == 3, cn
s = re.sub(r'\s*<span class="pillar-num">0\d</span>\n', "\n", s)

old_css = '''.scene-idea .pillar-list{
  position:absolute; right:var(--pad); top:100px; width:min(372px, 31vw);
  display:flex; flex-direction:column; gap:0; margin:0; padding:0; list-style:none;
  pointer-events:auto;
}
.scene-idea .pillar{
  display:grid; grid-template-columns:34px minmax(0,1fr); column-gap:var(--sp-3); align-items:start;
  padding:13px 0 14px; border-radius:0;
  border-top:1px solid rgba(230,235,242,.28);
  background:transparent; box-shadow:none;
  -webkit-backdrop-filter:none; backdrop-filter:none;
}
.scene-idea .pillar:last-child{border-bottom:1px solid rgba(230,235,242,.28)}'''
new_css = '''.scene-idea .pillar-list{
  position:absolute; right:var(--pad); top:100px; width:min(360px, 30vw);
  display:flex; flex-direction:column; gap:20px; margin:0; padding:0; list-style:none;
  pointer-events:auto;
}
.scene-idea .pillar{
  display:block; padding:0; border:0; border-radius:0;
  background:transparent; box-shadow:none;
  -webkit-backdrop-filter:none; backdrop-filter:none;
}'''
assert old_css in s, "B1"
s = s.replace(old_css, new_css, 1)

old_num = '''.scene-idea .pillar .pillar-num{
  margin-top:1px; height:22px; padding:0 5px; border-radius:2px;
  background:transparent; color:var(--md-primary); border:1px solid rgba(232,163,61,.62);
  font-weight:500; letter-spacing:.08em;
}
'''
assert old_num in s, "B2"
s = s.replace(old_num, "", 1)

old_h3 = ".scene-idea .pillar h3{font-size:var(--fs-16);line-height:1.35;font-weight:500;letter-spacing:.04em;color:rgba(236,240,247,.96);margin-bottom:3px;text-shadow:0 1px 2px rgba(0,0,0,.55)}"
new_h3 = ".scene-idea .pillar h3{font-size:var(--fs-16);line-height:1.35;font-weight:600;letter-spacing:.02em;color:rgba(238,242,249,.96);margin-bottom:4px;text-shadow:0 1px 2px rgba(0,0,0,.55)}"
assert old_h3 in s, "B3"
s = s.replace(old_h3, new_h3, 1)

# 移动端 .pillar padding
s = s.replace("  .scene-idea .pillar{padding:11px 0 12px;background:transparent;box-shadow:none;-webkit-backdrop-filter:none;backdrop-filter:none;border-radius:0}",
              "  .scene-idea .pillar{padding:0;background:transparent;box-shadow:none;-webkit-backdrop-filter:none;backdrop-filter:none;border-radius:0}", 1)
# 矮屏桌面 rule (was padding var(--sp-3) 0)
s = s.replace("  .scene-idea .pillar{padding:var(--sp-3) 0}", "  .scene-idea .pillar{padding:0}", 1)

# C) 删除 06 的三个描边文档按钮整块
i = s.find('<div class="dl-docs">')
j = s.find('</div>', s.find('PRD', i)) + len('</div>')
assert i != -1 and j > i, "C"
# 去掉前面缩进与尾部换行
line_start = s.rfind('\n', 0, i) + 1
s = s[:line_start] + s[j:].lstrip('\n')

# D) 查看源码胶囊与 下载完整版 统一（删掉 repo 专用 outlined 覆盖）
old_repo = ".dl-row--repo .dl-cta{background:transparent;color:var(--md-primary);box-shadow:inset 0 0 0 1px var(--md-outline)}\n"
assert old_repo in s, "D"
s = s.replace(old_repo, "", 1)

p.write_text(s, encoding="utf-8")
print("01 eyebrow / 02 pillars / 06 docs buttons / cta unified")
