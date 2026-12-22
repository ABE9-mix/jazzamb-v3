# -*- coding: utf-8 -*-
"""去掉 05/04 的「三屏」B 块；把「设想中的一晚」移到场景预设展示后；交换 04/05（04=场景，05=原理）；导航/吸附序号同步。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

# ---------- 1) 切出两个 section 块 ----------
c04 = s.find("  <!-- 04 · 机制与循环 -->")
c05 = s.find("  <!-- 05 · 场景与界面 -->")
c06 = s.find("  <!-- 06 · 下载 -->")
assert c04 != -1 and c05 > c04 and c06 > c05
mech = s[c04:c05]
scenes = s[c05:c06]

# ---------- 2) 从 mech 里取出 loop-example ----------
le_a = mech.find('      <div class="loop-example">')
assert le_a != -1
le_b = mech.find("</div>", mech.find("</p>", mech.find("ex-text", le_a))) + len("</div>")
loop_html = mech[le_a:le_b]
# 去掉块与其后空行
tail = mech[le_b:]
tail = tail.lstrip("\n")
mech = mech[:le_a] + tail

# ---------- 3) 从 scenes 去掉 B 块（三屏 / 只留三个动作） ----------
bkey = '<div class="sub-block">\n        <div class="sub-head">\n          <div class="sub-title">\n            <p class="eyebrow"><span class="eyebrow-badge">B</span>'
b_a = scenes.find(bkey)
assert b_a != -1, "B block"
# 回退到该 sub-block 前空行
b_a_full = scenes.rfind("\n", 0, b_a - 2) + 1
endmark = "\n      </div>\n    </div>\n  </section>"
b_end = scenes.find(endmark, b_a)
assert b_end != -1
scenes = scenes[:b_a_full] + scenes[b_end:]

# ---------- 4) 把 loop-example 插到场景展示（scene-showcase）之后、A sub-block 结束前 ----------
ins = scenes.rfind(endmark)
assert ins != -1
loop_ind = "\n".join(("        " + ln.strip()) if ln.strip() else ln for ln in loop_html.strip().splitlines())
scenes = scenes[:ins] + "\n\n" + loop_ind + scenes[ins:]

# ---------- 5) 重新编号 & 换底色节奏 class ----------
scenes = scenes.replace('  <!-- 05 · 场景与界面 -->', '  <!-- 04 · 场景与默认值 -->', 1)
scenes = scenes.replace('<section class="section section--alt" id="scenes"', '<section class="section" id="scenes"', 1)
scenes = scenes.replace('<p class="eyebrow"><span class="eyebrow-badge">05</span><span>场景与界面</span></p>',
                        '<p class="eyebrow"><span class="eyebrow-badge">04</span><span>场景与默认值</span></p>', 1)
scenes = scenes.replace('<h2 id="scenesTitle"><span class="hl">四种场合</span><span class="hl">三屏之内</span></h2>',
                        '<h2 id="scenesTitle"><span class="hl">四种场合</span><span class="hl">各有默认</span></h2>', 1)

mech = mech.replace('  <!-- 04 · 机制与循环 -->', '  <!-- 05 · 机制与原理 -->', 1)
mech = mech.replace('<section class="section" id="mechanism"', '<section class="section section--alt" id="mechanism"', 1)
mech = mech.replace('<p class="eyebrow"><span class="eyebrow-badge">04</span><span>机制与循环</span></p>',
                    '<p class="eyebrow"><span class="eyebrow-badge">05</span><span>机制与原理</span></p>', 1)

# ---------- 6) 重新拼装（scenes 在前，mech 在后） ----------
s = s[:c04] + scenes + mech + s[c06:]

# ---------- 7) 右侧导航 04/05 对调 ----------
old_rail = '''    <button type="button" class="rail-item" data-rail="mechanism" data-goto="mechanism" aria-label="04 机制与循环">04</button>
    <button type="button" class="rail-item" data-rail="scenes" data-goto="scenes" aria-label="05 场景与界面">05</button>'''
new_rail = '''    <button type="button" class="rail-item" data-rail="scenes" data-goto="scenes" aria-label="04 场景与默认值">04</button>
    <button type="button" class="rail-item" data-rail="mechanism" data-goto="mechanism" aria-label="05 机制与原理">05</button>'''
assert old_rail in s, "rail"
s = s.replace(old_rail, new_rail, 1)

# ---------- 8) JS：rail 顺序 / 03→04 吸附目标 ----------
assert 'var railSections = ["mechanism", "scenes", "download"];' in s
s = s.replace('var railSections = ["mechanism", "scenes", "download"];', 'var railSections = ["scenes", "mechanism", "download"];', 1)

old_snap = '''      var mech = document.getElementById("mechanism");
      if (!mech) return false;
      var my = Math.round(mech.getBoundingClientRect().top + window.pageYOffset);'''
new_snap = '''      var sec04 = document.getElementById("scenes");
      if (!sec04) return false;
      var my = Math.round(sec04.getBoundingClientRect().top + window.pageYOffset);'''
assert old_snap in s, "snap target"
s = s.replace(old_snap, new_snap, 1)

p.write_text(s, encoding="utf-8")
print("sections swapped, B block removed, loop-example moved")
