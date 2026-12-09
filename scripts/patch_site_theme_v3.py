# -*- coding: utf-8 -*-
"""发布页体检修正 v3：状态色变量、CMF 文字对比、消除剩余字号档位。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

# 1) 语义色变量
s = s.replace("--device-shadow:0 40px 90px -30px rgba(0,0,0,.85);",
              "--device-shadow:0 40px 90px -30px rgba(0,0,0,.85);\n    --ok:#38C172;\n    --warn:#FFB020;\n    --err:#E05252;")
s = s.replace("--device-shadow:0 30px 70px -30px rgba(60,45,25,.35);",
              "--device-shadow:0 30px 70px -30px rgba(60,45,25,.35);\n    --ok:#1E7A46;\n    --warn:#8A5A00;\n    --err:#B33A3A;")

# 2) 状态色 class
s = s.replace('.road-item.done h4::after{', '.st-ok{color:var(--ok)}\n  .st-warn{color:var(--warn)}\n  .st-err{color:var(--err)}\n  .road-item.done h4::after{')
s = s.replace('<span style="color:#FFB020">琥珀 · 慢呼吸</span>', '<span class="st-warn">琥珀 · 慢呼吸</span>')
s = s.replace('<span style="color:#38C172">绿 · 常亮 20%</span>', '<span class="st-ok">绿 · 常亮 20%</span>')
s = s.replace('<span style="color:#E05252">红 · 1Hz 双闪</span>', '<span class="st-err">红 · 1Hz 双闪</span>')

# 3) CMF 铜色 chip 改深色文字
s = s.replace('<div class="cmf" style="background:#A98A52">#A98A52 点缀</div>',
              '<div class="cmf" style="background:#A98A52;color:#2A2118">#A98A52 点缀</div>')

# 4) 行内字号归一
inline = {
    'font-size:12.5px': 'font-size:12px',
    'font-size:13px': 'font-size:14px',
    'font-size:14.5px': 'font-size:14px',
    'font-size:15px': 'font-size:16px',
    'font-size:40px': 'font-size:42px',
}
for a, b in inline.items():
    s = s.replace(a, b)

# 5) .mark 字号
s = s.replace(".mark{width:30px;height:30px;border-radius:9px;background:var(--accent);color:var(--mark-fg);display:grid;place-items:center;font-weight:600;font-size:15px}",
              ".mark{width:30px;height:30px;border-radius:9px;background:var(--accent);color:var(--mark-fg);display:grid;place-items:center;font-weight:600;font-size:16px}")

p.write_text(s, encoding="utf-8")
print("patched v3")
