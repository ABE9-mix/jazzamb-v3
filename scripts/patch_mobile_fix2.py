# -*- coding: utf-8 -*-
"""移动端再修：barsSeg 按钮高度 44 + 灵动岛固定安全区。"""
import io

p = r"F:\Audio\jazzamb-v3\web\templates\mobile.html"
s = io.open(p, encoding="utf-8").read()

extra = '''
  #barsSeg button{min-height:44px}
  @media (max-width:430px){.topbar{padding-top:28px}}
'''
idx = s.rfind("</style>")
assert idx > 0
s = s[:idx] + extra + s[idx:]
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("mobile fix 2 applied")
