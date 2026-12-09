# -*- coding: utf-8 -*-
"""demo 接入 MiSans 网页字体（访客机器没装 MiSans 时不再回退雅黑）。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\demo\index.html")
s = p.read_text(encoding="utf-8")

block = '''<style>
  @font-face{font-family:"MiSans";src:url("fonts/MiSans-Light.woff2") format("woff2");font-weight:300;font-style:normal;font-display:swap}
  @font-face{font-family:"MiSans";src:url("fonts/MiSans-Medium.woff2") format("woff2");font-weight:500;font-style:normal;font-display:swap}
  @font-face{font-family:"MiSans";src:url("fonts/MiSans-Demibold.woff2") format("woff2");font-weight:600;font-style:normal;font-display:swap}
</style>
'''

if "fonts/MiSans-Light.woff2" not in s:
    i = s.find("</head>")
    assert i != -1
    s = s[:i] + block + s[i:]
    p.write_text(s, encoding="utf-8")
    print("demo fonts wired")
else:
    print("already wired")
