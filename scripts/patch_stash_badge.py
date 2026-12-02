# -*- coding: utf-8 -*-
"""替换 badge.title 行（按行号定位，避开转义问题）。"""
import io

p = r"F:\Audio\jazzamb-v3\web\templates\mobile.html"
lines = io.open(p, encoding="utf-8").readlines()
target = None
for i, ln in enumerate(lines):
    if "badge.title" in ln and "当前输入模式" in ln:
        target = i
        break
assert target is not None, "badge.title 行未找到"

indent = " " * (len(lines[target]) - len(lines[target].lstrip()))
block = [
    f"{indent}const describe = (kind) => {{\n",
    f"{indent}  const cm = Number((state.committedCounts || {{}})[kind]) || 0;\n",
    f"{indent}  if (modeHasContent(kind)) return cm > 0 ? `●待确认(已提交${{cm}})` : \"●待确认\";\n",
    f"{indent}  return cm > 0 ? `●已提交${{cm}}` : \"○\";\n",
    f"{indent}}};\n",
    f"{indent}badge.title = `当前输入模式：${{TAB_LABEL[inputMode]}}｜旋律 ${{describe(\"melody\")}} 律动 ${{describe(\"rhythm\")}}（点击切换）`;\n",
]
lines[target:target + 1] = block
io.open(p, "w", encoding="utf-8", newline="\n").writelines(lines)
print("badge.title replaced")
