# -*- coding: utf-8 -*-
"""移动端修复：黑键 44px 点击区 + 灵动岛安全区。"""
import io
import re

p = r"F:\Audio\jazzamb-v3\web\templates\mobile.html"
s = io.open(p, encoding="utf-8").read()

# 1) 黑键最小宽度 44px
s = s.replace(".key-black{", ".key-black{min-width:44px;", 1)

# 2) 顶部安全区（灵动岛）
# 在 .topbar{...} 规则里加 padding-top
def add_safe(m):
    block = m.group(0)
    if "safe-area-inset-top" in block:
        return block
    return block.replace(".topbar{", ".topbar{padding-top:max(10px,env(safe-area-inset-top));", 1)

s = re.sub(r"\.topbar\{[^}]*\}", add_safe, s, count=1)
if "safe-area-inset-top" not in s:
    # fallback：在 </style> 前加规则
    idx = s.rfind("</style>")
    s = s[:idx] + "\n  .topbar{padding-top:max(10px,env(safe-area-inset-top))}\n" + s[idx:]

io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("mobile fixes applied")
