# -*- coding: utf-8 -*-
"""横幅背景：缩小到一屏内、移到导航下方、降低存在感。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

old = """  .hero::after{
    content:"INDOOR AMBIENT JAZZ ENGINE";
    position:absolute;left:0;right:0;top:26px;z-index:0;
    font-size:clamp(56px,9.2vw,148px);font-weight:700;letter-spacing:.02em;line-height:1;
    white-space:nowrap;text-align:center;
    color:var(--text);opacity:.055;pointer-events:none;
  }
  @media(max-width:680px){
    .hero::after{top:14px;letter-spacing:.01em;opacity:.05}
  }"""
new = """  .hero::after{
    content:"INDOOR AMBIENT JAZZ ENGINE";
    position:absolute;left:0;right:0;top:92px;z-index:0;
    font-size:clamp(34px,5.3vw,92px);font-weight:700;letter-spacing:.02em;line-height:1;
    white-space:nowrap;text-align:center;
    color:var(--text);opacity:.05;pointer-events:none;
  }
  @media(max-width:680px){
    .hero::after{top:78px;letter-spacing:.01em;opacity:.045}
  }"""
assert old in s, "banner css"
s = s.replace(old, new, 1)
p.write_text(s, encoding="utf-8")
print("横幅已调整")
