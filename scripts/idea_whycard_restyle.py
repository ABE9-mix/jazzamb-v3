# -*- coding: utf-8 -*-
"""02 Why jazz 图块：改为主陈述块（粗琥珀左线 + 大号 Why jazz 标签 + 20px 正文），与右上细线说明点区分。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

old = """.scene-idea .why-card{
  position:static;left:auto;top:auto;transform:none;width:auto;
  padding:22px 26px 24px;border-radius:var(--shape-2xl);
  background:rgba(21,26,33,.95);-webkit-backdrop-filter:blur(18px);backdrop-filter:blur(18px);
  box-shadow:var(--elev-3);
}
.scene-idea .why-card .eyebrow{margin-bottom:var(--sp-3)}
.scene-idea .why-body{font-size:var(--fs-16);line-height:1.6;font-weight:300;color:var(--md-on-surface-variant);max-width:30em;text-wrap:pretty}"""
new = """/* 02 Why jazz 图块：主陈述块（2px 琥珀竖线 + 大号 Why jazz 标签 + 20px 正文）—— 与右上细线列表式说明点区分 */
.scene-idea .why-card{
  position:static;left:auto;top:auto;transform:none;width:auto;
  padding:2px 0 2px 24px;border-left:2px solid var(--md-primary);
  border-radius:0;background:transparent;
  box-shadow:none;-webkit-backdrop-filter:none;backdrop-filter:none;
}
.scene-idea .why-card .eyebrow{margin-bottom:16px}
.scene-idea .why-card .eyebrow > span:last-child{
  font-size:var(--fs-quote);line-height:1.05;font-weight:600;letter-spacing:-.01em;
  color:var(--md-on-surface);text-shadow:0 2px 12px rgba(0,0,0,.5);
}
.scene-idea .why-body{font-size:var(--fs-20);line-height:1.55;font-weight:300;color:rgba(230,235,242,.75);max-width:22em;text-wrap:pretty;text-shadow:0 1px 10px rgba(0,0,0,.45)}"""
assert old in s
s = s.replace(old, new, 1)

# 移动端：why-card 保留左线 + 左内边距（原 padding:0）
old_m = "  .scene-idea .why-card{padding:0;background:transparent;box-shadow:none;-webkit-backdrop-filter:none;backdrop-filter:none;border-radius:0;max-height:none;overflow:visible}"
new_m = "  .scene-idea .why-card{padding:2px 0 2px 16px;border-left:2px solid var(--md-primary);background:transparent;box-shadow:none;-webkit-backdrop-filter:none;backdrop-filter:none;border-radius:0;max-height:none;overflow:visible}"
assert old_m in s
s = s.replace(old_m, new_m, 1)

# 矮屏桌面：padding 收紧但保留左线
old_h = "  .scene-idea .why-card{padding:22px 24px}"
new_h = "  .scene-idea .why-card{padding:2px 0 2px 22px}"
assert old_h in s
s = s.replace(old_h, new_h, 1)

p.write_text(s, encoding="utf-8")
print("why-card restyled as statement block")
