# -*- coding: utf-8 -*-
import io
p = r"F:\Audio\jazzamb-v3\web\templates\index.html"
lines = io.open(p, encoding="utf-8").readlines()
for i, ln in enumerate(lines):
    if "独立电平 / 静音" in ln:
        lines[i] = '        <div class="arc-label" style="margin-top:6px">当前演奏声部（只读）</div>\n'
        print("replaced line", i + 1)
io.open(p, "w", encoding="utf-8", newline="\n").writelines(lines)
