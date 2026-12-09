# -*- coding: utf-8 -*-
"""横幅再放大（只留一两个字母溢出），并与标题略微相叠。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

# 1) hero 顶部留白：让横幅与标题略微相叠
old = ".hero{padding:344px 0 122px;position:relative;overflow:hidden}"
new = ".hero{padding:380px 0 122px;position:relative;overflow:hidden}"
assert old in s, "hero padding"
s = s.replace(old, new, 1)

old_m = ".hero{padding:176px 0 64px}"
new_m = ".hero{padding:120px 0 64px}"
assert old_m in s, "hero mobile"
s = s.replace(old_m, new_m, 1)

# 2) 横幅更大：1440 下约 193px，"INDOOR AMBIENT" 只溢出 1~2 个字母
old_b = """    position:absolute;left:50%;top:26px;transform:translateX(-50%);z-index:0;
    font-size:clamp(60px,10vw,176px);font-weight:800;font-style:italic;
    letter-spacing:.01em;line-height:1.04;white-space:pre;text-align:center;
    color:var(--text);opacity:.038;pointer-events:none;
  }
  @media(max-width:680px){
    .hero::after{top:20px;font-size:clamp(40px,13vw,64px);opacity:.034}
  }"""
new_b = """    position:absolute;left:50%;top:26px;transform:translateX(-50%);z-index:0;
    /* 13.4vw：1440 下约 193px，"INDOOR AMBIENT" 只溢出 1~2 个字母 */
    font-size:clamp(40px,13.4vw,232px);font-weight:800;font-style:italic;
    letter-spacing:.01em;line-height:1.04;white-space:pre;text-align:center;
    color:var(--text);opacity:.038;pointer-events:none;
  }
  @media(max-width:680px){
    .hero::after{top:20px;opacity:.034}
  }"""
assert old_b in s, "banner"
s = s.replace(old_b, new_b, 1)

p.write_text(s, encoding="utf-8")
print("横幅已放大并与标题略叠")
