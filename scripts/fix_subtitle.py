# -*- coding: utf-8 -*-
import io
p = r"F:\Audio\jazzamb-v3\web\templates\index.html"
lines = io.open(p, encoding="utf-8").readlines()
for i, ln in enumerate(lines):
    if "5 通道独立电平" in ln:
        lines[i] = '          <div class="sub">5 声部当前演奏 · 曲式结构调度</div>\n'
        print("replaced line", i + 1)
io.open(p, "w", encoding="utf-8", newline="\n").writelines(lines)
