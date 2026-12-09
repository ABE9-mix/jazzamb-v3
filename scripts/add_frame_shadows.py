# -*- coding: utf-8 -*-
"""演示窗两层阴影：硬阴影贴边强化形状 + 软阴影拉开与背景的层级。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

# 1) 深色主题令牌
old_dark = "  --device-shadow:0 40px 90px -30px rgba(0,0,0,.85);"
new_dark = ("  --device-shadow:0 40px 90px -30px rgba(0,0,0,.85);\n"
            "  /* 演示窗两层阴影：硬（贴边，强化形状）+ 软（拉开层级） */\n"
            "  --frame-shadow-hard:0 3px 0 0 rgba(0,0,0,.9);\n"
            "  --frame-shadow-soft:0 34px 76px -26px rgba(0,0,0,.78);")
if "--frame-shadow-hard" not in s:
    assert old_dark in s, "dark token"
    s = s.replace(old_dark, new_dark, 1)

# 2) 浅色主题令牌
old_light = "  --device-shadow:0 30px 70px -30px rgba(60,45,25,.35);"
new_light = ("  --device-shadow:0 30px 70px -30px rgba(60,45,25,.35);\n"
             "  --frame-shadow-hard:0 3px 0 0 rgba(60,45,25,.34);\n"
             "  --frame-shadow-soft:0 34px 76px -26px rgba(60,45,25,.30);")
if s.count("--frame-shadow-hard") < 2:
    assert old_light in s, "light token"
    s = s.replace(old_light, new_light, 1)

# 3) 应用到演示窗（去掉原来的内描边）
old_box = "    box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--accent) 12%,transparent);\n  }\n  .demo-frame iframe{"
new_box = ("    /* 硬阴影在上（贴边、零模糊，强化圆角矩形的形状），软阴影在下（拉开与背景的层级） */\n"
           "    box-shadow:var(--frame-shadow-hard),var(--frame-shadow-soft);\n"
           "  }\n  .demo-frame iframe{")
assert old_box in s, "demo-frame box-shadow"
s = s.replace(old_box, new_box, 1)

p.write_text(s, encoding="utf-8")
print("两层阴影已加")
print("  hard 出现次数:", s.count("--frame-shadow-hard"))
print("  soft 出现次数:", s.count("--frame-shadow-soft"))
