# -*- coding: utf-8 -*-
"""横幅：再放大、上移，并给 hero 留出顶部空间，避免压住标题与图标。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

# 1) hero 顶部留白：让内容整体下移到横幅之下
old_hero = ".hero{padding:150px 0 122px;position:relative;overflow:hidden}"
new_hero = ".hero{padding:344px 0 122px;position:relative;overflow:hidden}"
assert old_hero in s, "hero padding"
s = s.replace(old_hero, new_hero, 1)

old_hero_m = ".hero{padding:88px 0 64px}"
new_hero_m = ".hero{padding:176px 0 64px}"
assert old_hero_m in s, "hero mobile padding"
s = s.replace(old_hero_m, new_hero_m, 1)

# 2) 横幅：更大 + 上移
old_banner = """  .hero::after{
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
new_banner = """  .hero::after{
    /* 两行，避免单行溢出太多只露出两个词；\\A 在 white-space:pre 下换行 */
    content:"INDOOR AMBIENT\\A JAZZ ENGINE";
    /* 上移到导航后方（导航是毛玻璃，横幅透过它仍然成立），不压标题与图标 */
    position:absolute;left:50%;top:26px;transform:translateX(-50%);z-index:0;
    font-size:clamp(60px,10vw,176px);font-weight:800;font-style:italic;
    letter-spacing:.01em;line-height:1.04;white-space:pre;text-align:center;
    color:var(--text);opacity:.038;pointer-events:none;
  }
  @media(max-width:680px){
    .hero::after{top:20px;font-size:clamp(40px,13vw,64px);opacity:.034}
  }"""
assert old_banner in s, "banner"
s = s.replace(old_banner, new_banner, 1)

p.write_text(s, encoding="utf-8")
print("横幅已放大上移；hero 顶部留白 150→344 / 88→176")
