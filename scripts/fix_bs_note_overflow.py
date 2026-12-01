# -*- coding: utf-8 -*-
"""修乐队状态条小字溢出（390px 下 reason 文本太长）。"""
import io

p = r"F:\Audio\jazzamb-v3\web\templates\index.html"
s = io.open(p, encoding="utf-8").read()

anchor = "  .band-status"
assert anchor in s

css = '''  /* 状态条小字单行省略，避免长 reason（如 structural_changed: ...）撑破卡片 */
  .band-status #bs-note,
  .band-status .bs-note{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:100%;min-width:0}
  .band-status .bs-sub{min-width:0;overflow:hidden}
''' + anchor

s = s.replace(anchor, css, 1)
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("band-status overflow fixed")