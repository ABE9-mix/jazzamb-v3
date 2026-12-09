# -*- coding: utf-8 -*-
"""横幅改为两行，避免溢出过多只露出两个词。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

old = """  .hero::after{
    content:"INDOOR AMBIENT JAZZ ENGINE";
    /* left:50% + translateX(-50%) 保证超出屏幕时仍然居中（text-align 做不到） */
    position:absolute;left:50%;top:74px;transform:translateX(-50%);z-index:0;
    font-size:clamp(64px,10.4vw,180px);font-weight:800;font-style:italic;
    letter-spacing:.01em;line-height:1;white-space:nowrap;
    color:var(--text);opacity:.038;pointer-events:none;
  }
  @media(max-width:680px){
    .hero::after{top:66px;opacity:.034}
  }"""
new = """  .hero::after{
    /* 两行，避免单行溢出太多只露出两个词；\\A 在 white-space:pre 下换行 */
    content:"INDOOR AMBIENT\\A JAZZ ENGINE";
    position:absolute;left:50%;top:96px;transform:translateX(-50%);z-index:0;
    font-size:clamp(48px,8.4vw,148px);font-weight:800;font-style:italic;
    letter-spacing:.01em;line-height:1.04;white-space:pre;text-align:center;
    color:var(--text);opacity:.038;pointer-events:none;
  }
  @media(max-width:680px){
    .hero::after{top:84px;opacity:.034}
  }"""
assert old in s, "banner css"
s = s.replace(old, new, 1)
p.write_text(s, encoding="utf-8")
print("横幅已改两行")
