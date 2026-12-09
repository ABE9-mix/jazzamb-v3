# -*- coding: utf-8 -*-
"""发布页体检修正 v2：亮色对比度、字号阶梯收敛、移动端溢出。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

# ---- 亮色对比度 ----
s = s.replace("--accent:#A5641A;", "--accent:#8C5312;")
s = s.replace("--accent-soft:rgba(165,100,26,.09);", "--accent-soft:rgba(140,83,18,.09);")
s = s.replace("--accent-line:rgba(165,100,26,.32);", "--accent-line:rgba(140,83,18,.34);")
s = s.replace("--dim:#6B7684;", "--dim:#5E6A78;")

# ---- 字号统一到 12 / 14 / 16 / 20 / 28 / 42 / 64 ----
repl = {
    "font-size:10.5px;color:rgba(255,255,255,.85)": "font-size:12px;color:rgba(255,255,255,.88)",
    ".demo-tag{font-size:11px;": ".demo-tag{font-size:12px;",
    ".loop-step .k{font-family:var(--mono);font-size:11px;": ".loop-step .k{font-family:var(--mono);font-size:12px;",
    ".arch-cell .n{font-family:var(--mono);font-size:11px;": ".arch-cell .n{font-family:var(--mono);font-size:12px;",
    ".hw-item b{display:block;color:var(--text);font-size:11.5px;": ".hw-item b{display:block;color:var(--text);font-size:12px;",
    ".shot figcaption span{color:var(--dim);font-family:var(--mono);font-size:12px}": ".shot figcaption span{color:var(--dim);font-family:var(--mono);font-size:12px}",
    ".device-cap{margin-top:18px;font-size:12.5px;": ".device-cap{margin-top:18px;font-size:12px;",
    ".time{font-size:12.5px;": ".time{font-size:12px;",
    ".spec span{display:block;margin-top:10px;font-size:12.5px;": ".spec span{display:block;margin-top:10px;font-size:12px;",
    ".req{margin-top:34px;font-size:13px;": ".req{margin-top:34px;font-size:14px;",
    ".demo-note{grid-column:1/-1;font-size:14.5px;": ".demo-note{grid-column:1/-1;font-size:14px;",
    ".scene p{font-size:14.5px;": ".scene p{font-size:14px;",
    ".loop-step p{font-size:14.5px;": ".loop-step p{font-size:14px;",
    ".dl-card .sub{font-size:14.5px;": ".dl-card .sub{font-size:14px;",
    ".loop-foot{margin-top:44px;padding-top:30px;border-top:1px solid var(--line);font-size:15px;":
        ".loop-foot{margin-top:44px;padding-top:30px;border-top:1px solid var(--line);font-size:16px;",
    ".btn{display:inline-flex;align-items:center;justify-content:center;gap:10px;height:54px;padding:0 30px;border-radius:999px;font-weight:500;font-size:15px;":
        ".btn{display:inline-flex;align-items:center;justify-content:center;gap:10px;height:54px;padding:0 30px;border-radius:999px;font-weight:500;font-size:16px;",
    ".reason p{color:var(--muted);font-size:15.5px;": ".reason p{color:var(--muted);font-size:16px;",
    "body{\n    background:var(--bg);color:var(--text);font-family:var(--font);\n    font-size:17px;":
        "body{\n    background:var(--bg);color:var(--text);font-family:var(--font);\n    font-size:16px;",
    ".hero .lede{margin-top:32px;font-size:18px;": ".hero .lede{margin-top:32px;font-size:16px;",
    ".scene h4{font-size:18px;": ".scene h4{font-size:20px;",
    ".loop-step h4{font-size:18px;": ".loop-step h4{font-size:20px;",
    ".dl-card h3{font-size:24px;": ".dl-card h3{font-size:20px;",
    ".arch-cell h4{font-size:17px;": ".arch-cell h4{font-size:20px;",
    ".road-item h4{font-size:17px;": ".road-item h4{font-size:20px;",
    ".brand{display:flex;align-items:center;gap:12px;font-weight:500;letter-spacing:.02em;font-size:17px}":
        ".brand{display:flex;align-items:center;gap:12px;font-weight:500;letter-spacing:.02em;font-size:16px}",
    ".reason h3{font-size:20px;": ".reason h3{font-size:20px;",
    ".sec-head h2{font-size:42px;": ".sec-head h2{font-size:42px;",
}
for a, b in repl.items():
    if a in s:
        s = s.replace(a, b)
    else:
        print("未匹配:", a[:70])

# demo-note 控制行宽
s = s.replace(".demo-note{grid-column:1/-1;font-size:14px;color:var(--dim);border-left:2px solid var(--accent-line);padding-left:20px;margin-top:12px;line-height:1.95}",
              ".demo-note{grid-column:1/-1;font-size:14px;color:var(--dim);border-left:2px solid var(--accent-line);padding-left:20px;margin-top:12px;line-height:1.95;max-width:46em}")

# ---- Loop 标题：去掉 nowrap，允许换行 ----
s = s.replace('<h2 style="font-size:34px;white-space:nowrap;max-width:none">用户状态 → 环境状态 → 音乐 → 用户</h2>',
              '<h2>用户状态 → 环境状态 → 音乐 → 用户</h2>')

# ---- 下载信息行：第一列不换行 ----
s = s.replace(".dl-meta div{display:flex;justify-content:space-between;border-bottom:1px dashed var(--line);padding-bottom:8px}",
              ".dl-meta div{display:flex;justify-content:space-between;gap:16px;border-bottom:1px dashed var(--line);padding-bottom:8px}\n  .dl-meta div span:first-child{white-space:nowrap;flex:none}")

p.write_text(s, encoding="utf-8")
print("patched v2")
