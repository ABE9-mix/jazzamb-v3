# -*- coding: utf-8 -*-
"""02 说明点：移到右上、去掉底、线性线框风格；pointer-events 恢复（可拖）；移动端改为 scene-shell 底部 sheet 容纳 why-card + pillars。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

# ---------- 1) HTML：把 <ol class="pillar-list"> 移出 .why-stack，成为 .scene-shell 的直接子元素 ----------
i = s.find('<section class="scene scene-idea"')
j = s.find('</section>', i)
assert i != -1 and j != -1
sec = s[i:j]
a = sec.find('          <ol class="pillar-list"')
b = sec.find('</ol>', a) + len('</ol>')
assert a != -1 and b > a
ol_block = sec[a:b]
# 移除（连同前面的换行缩进）
sec = sec[:a].rstrip() + '\n' + sec[b:]
# 找到 </article> 后 why-stack 的 </div>
k = sec.find('</article>')
k2 = sec.find('</div>', k)
assert k != -1 and k2 != -1
# 在 why-stack 结束 </div> 之后插入 ol（缩进 8 空格）
insert_at = k2 + len('</div>')
# 该 </div> 行可能带缩进：找到它的行首
line_start = sec.rfind('\n', 0, k2) + 1
indent = sec[line_start:k2]
# 重建 ol 缩进：原来是 10 空格（why-stack 内），改为 8 空格
ol_lines = []
for ln in ol_block.splitlines():
    if ln.startswith('  '):
        ol_lines.append(ln[2:])
    else:
        ol_lines.append(ln)
ol_new = '\n'.join(ol_lines).lstrip()
ol_new = '\n'.join(('        ' + x) if x.strip() else x for x in ol_new.splitlines())
sec = sec[:k2 + len('</div>')] + '\n\n' + ol_new + sec[k2 + len('</div>'):]
s = s[:i] + sec + s[j:]

# ---------- 2) 桌面 CSS：02 说明点 → 右上线性风格 ----------
old_css = """.scene-idea .pillar-list{display:flex;flex-direction:column;gap:var(--sp-3);margin:0;padding:0;list-style:none}
.scene-idea .pillar{
  display:grid;grid-template-columns:30px minmax(0,1fr);column-gap:var(--sp-3);align-items:start;
  padding:15px 22px 16px;border-radius:var(--shape-lg);
  background:rgba(21,26,33,.92);-webkit-backdrop-filter:blur(18px);backdrop-filter:blur(18px);
  box-shadow:var(--elev-1);
}"""
new_css = """/* 说明点：右上角，线性线框风格（透明底 + 细线），与主界面填充卡片刻意拉开差距 */
.scene-idea .pillar-list{
  position:absolute; right:0; top:100px; width:min(372px, 31vw);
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
.scene-idea .pillar:last-child{border-bottom:1px solid rgba(230,235,242,.28)}"""
assert old_css in s
s = s.replace(old_css, new_css, 1)

old_num = ".scene-idea .pillar .pillar-num{margin-top:2px}"
new_num = """.scene-idea .pillar .pillar-num{
  margin-top:1px; height:22px; padding:0 5px; border-radius:2px;
  background:transparent; color:var(--md-primary); border:1px solid rgba(232,163,61,.62);
  font-weight:500; letter-spacing:.08em;
}"""
assert old_num in s
s = s.replace(old_num, new_num, 1)

old_h3 = ".scene-idea .pillar h3{font-size:var(--fs-16);line-height:1.4;font-weight:600;letter-spacing:0;color:var(--md-on-surface);margin-bottom:2px}"
new_h3 = ".scene-idea .pillar h3{font-size:var(--fs-16);line-height:1.35;font-weight:500;letter-spacing:.04em;color:rgba(236,240,247,.96);margin-bottom:3px;text-shadow:0 1px 2px rgba(0,0,0,.55)}"
assert old_h3 in s
s = s.replace(old_h3, new_h3, 1)

old_p = ".scene-idea .pillar p{font-size:var(--fs-14);line-height:1.6;font-weight:300;color:var(--md-on-surface-variant);text-wrap:pretty}"
new_p = ".scene-idea .pillar p{font-size:var(--fs-14);line-height:1.55;font-weight:300;color:rgba(226,232,242,.72);text-wrap:pretty;text-shadow:0 1px 2px rgba(0,0,0,.55)}"
assert old_p in s
s = s.replace(old_p, new_p, 1)

# ---------- 3) 移动端：sheet 换成 .scene-shell 承接（why-stack 静态 + pillar-list 静态） ----------
old_mob = """  .scene-idea .why-stack{
    left:0;right:0;top:auto;bottom:0;transform:none;width:auto;
    max-height:calc(100svh - 72px);overflow-y:auto;
    padding:var(--sp-5) var(--pad) calc(var(--sp-5) + env(safe-area-inset-bottom,0px));
    gap:10px;border-radius:28px 28px 0 0;background:rgba(21,26,33,.95);
    -webkit-backdrop-filter:blur(18px);backdrop-filter:blur(18px);
  }
  .scene-idea .why-card{padding:0;background:transparent;box-shadow:none;-webkit-backdrop-filter:none;backdrop-filter:none;border-radius:0;max-height:none;overflow:visible}
  .scene-idea .pillar{padding:12px 14px;background:var(--md-surface-container-high);box-shadow:none;-webkit-backdrop-filter:none;backdrop-filter:none}"""
new_mob = """  .scene-idea .scene-shell{
    position:absolute;left:0;right:0;top:auto;bottom:0;height:auto;max-width:none;margin:0;padding:0;
    max-height:calc(100svh - 72px);overflow-y:auto;
    border-radius:28px 28px 0 0;background:rgba(21,26,33,.95);
    -webkit-backdrop-filter:blur(18px);backdrop-filter:blur(18px);
  }
  .scene-idea .scene-shell::after{content:"";display:block;height:calc(var(--sp-5) + env(safe-area-inset-bottom,0px))}
  .scene-idea .scene-shell::before{content:"";display:block;height:var(--sp-5)}
  .scene-idea .why-stack{position:static;left:auto;right:auto;top:auto;bottom:auto;transform:none;width:auto;
    max-height:none;overflow:visible;padding:0 var(--pad);gap:10px;border-radius:0;background:transparent;
    -webkit-backdrop-filter:none;backdrop-filter:none;margin-bottom:12px}
  .scene-idea .why-card{padding:0;background:transparent;box-shadow:none;-webkit-backdrop-filter:none;backdrop-filter:none;border-radius:0;max-height:none;overflow:visible}
  .scene-idea .pillar-list{position:static;right:auto;top:auto;width:auto;padding:0 var(--pad)}
  .scene-idea .pillar{padding:11px 0 12px;background:transparent;box-shadow:none;-webkit-backdrop-filter:none;backdrop-filter:none;border-radius:0}"""
assert old_mob in s
s = s.replace(old_mob, new_mob, 1)

# ---------- 4) 矮屏桌面：线性 pillar 不要左右 padding ----------
s = s.replace("  .scene-idea .pillar{padding:var(--sp-3) var(--sp-4)}", "  .scene-idea .pillar{padding:var(--sp-3) 0}", 1)

p.write_text(s, encoding="utf-8")
print("02 pillars restyled (top-right, linear, no bg) + mobile sheet on scene-shell")
