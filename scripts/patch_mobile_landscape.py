# -*- coding: utf-8 -*-
"""给移动端页面加横屏布局：MIDI 键盘横向铺满，最大化利用率。"""
import io

p = r"F:\Audio\jazzamb-v3\web\templates\mobile.html"
s = io.open(p, encoding="utf-8").read()

landscape = '''
  /* ---------- 横屏：键盘横向铺满，主要操作区最大化 ---------- */
  @media (orientation: landscape) and (max-height: 520px) {
    .topbar{padding:6px 10px}
    .dashboard{gap:8px;padding:8px}
    .status-card{grid-column:span 12;padding:8px 12px}
    .status-card .last-msg,.status-card .status-stat{display:none}
    .melody-card{grid-column:span 12;padding:10px;order:-1}
    .melody-card .toolbar,.melody-card .stats-row{display:none}
    .piano-scroll{overflow-x:visible}
    .piano{min-width:100%;width:100%;height:42vh}
    .rhythm-card{grid-column:span 7;padding:10px}
    .sensor-card{grid-column:span 5;padding:10px}
    .sensor-grid{grid-template-columns:repeat(3,minmax(0,1fr))}
    .log-card{display:none}
  }
'''

idx = s.rfind("</style>")
assert idx > 0, "style close not found"
s = s[:idx] + landscape + s[idx:]
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("landscape CSS inserted")
