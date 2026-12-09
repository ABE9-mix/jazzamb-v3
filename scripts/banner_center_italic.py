# -*- coding: utf-8 -*-
"""横幅：居中（可溢出）、斜体、字重 800，并接入 MiSans Heavy 真实字重。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

# 1) 接入 Heavy 字重
old_face = '@font-face{font-family:"MiSans Web";src:url("assets/fonts/MiSans-Demibold.woff2") format("woff2");font-weight:600;font-style:normal;font-display:swap}'
new_face = (old_face + '\n'
            '  @font-face{font-family:"MiSans Web";src:url("assets/fonts/MiSans-Heavy.woff2") format("woff2");font-weight:800;font-style:normal;font-display:swap}')
assert old_face in s, "font-face 600"
s = s.replace(old_face, new_face, 1)

# 2) 横幅样式：居中 + 斜体 + 更重 + 更大（允许溢出）
old = """  .hero::after{
    content:"INDOOR AMBIENT JAZZ ENGINE";
    position:absolute;left:0;right:0;top:92px;z-index:0;
    font-size:clamp(34px,5.3vw,92px);font-weight:700;letter-spacing:.02em;line-height:1;
    white-space:nowrap;text-align:center;
    color:var(--text);opacity:.05;pointer-events:none;
  }
  @media(max-width:680px){
    .hero::after{top:78px;letter-spacing:.01em;opacity:.045}
  }"""
new = """  .hero::after{
    content:"INDOOR AMBIENT JAZZ ENGINE";
    /* left:50% + translateX(-50%) 保证超出屏幕时仍然居中（text-align 做不到） */
    position:absolute;left:50%;top:84px;transform:translateX(-50%);z-index:0;
    font-size:clamp(64px,10.4vw,180px);font-weight:800;font-style:italic;
    letter-spacing:.01em;line-height:1;white-space:nowrap;
    color:var(--text);opacity:.05;pointer-events:none;
  }
  @media(max-width:680px){
    .hero::after{top:72px;opacity:.045}
  }"""
assert old in s, "banner css"
s = s.replace(old, new, 1)

p.write_text(s, encoding="utf-8")
print("横幅：居中 / 斜体 / 800 字重")
print("  Heavy 字重已接入:", "MiSans-Heavy.woff2" in s)
