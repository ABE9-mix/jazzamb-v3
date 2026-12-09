# -*- coding: utf-8 -*-
"""修正声明顺序：demoFrame/demoIframe 必须先于引用它的 MutationObserver。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

decl_start = s.find("const demoFrame = document.getElementById('demoFrame');")
assert decl_start != -1, "decl not found"
decl_end = s.find("\n\n", decl_start)
assert decl_end > decl_start
decl = s[decl_start:decl_end]

# 从原位置移除
s = s[:decl_start] + s[decl_end + 2:]

# 插到主题 observer 所在注释块之前
obs = s.find("new MutationObserver(() => {")
assert obs != -1, "observer not found"
# 往前找该 observer 前的注释起点（Hero 图标块）
anchor = s.find("/* ---------- Hero 图标：点云聚合")
assert anchor != -1 and anchor < obs, "hero block"
s = s[:anchor] + decl + "\n\n" + s[anchor:]

p.write_text(s, encoding="utf-8")

chk = s.find("const demoFrame")
obs2 = s.find("new MutationObserver(() => {")
print(f"decl@{chk}  observer@{obs2}  ->", "顺序正确" if chk < obs2 else "仍有问题")
