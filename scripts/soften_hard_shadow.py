# -*- coding: utf-8 -*-
"""硬阴影加一点模糊：保留足够深的颜色，边缘不必锐利。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

old_dark = "  --frame-shadow-hard:0 3px 0 0 rgba(0,0,0,.9);"
new_dark = "  --frame-shadow-hard:0 5px 8px -2px rgba(0,0,0,.95);"
assert old_dark in s, "dark hard"
s = s.replace(old_dark, new_dark, 1)

old_light = "  --frame-shadow-hard:0 3px 0 0 rgba(60,45,25,.34);"
new_light = "  --frame-shadow-hard:0 5px 8px -2px rgba(60,45,25,.46);"
assert old_light in s, "light hard"
s = s.replace(old_light, new_light, 1)

s = s.replace("/* 硬阴影在上（贴边、零模糊，强化圆角矩形的形状），软阴影在下（拉开与背景的层级） */",
              "/* 硬阴影在上（贴边、轻微模糊、颜色够深，强化圆角矩形的形状），软阴影在下（拉开与背景的层级） */")

p.write_text(s, encoding="utf-8")
print("硬阴影已加模糊")
print("  dark :", new_dark.strip())
print("  light:", new_light.strip())
