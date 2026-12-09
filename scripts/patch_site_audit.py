# -*- coding: utf-8 -*-
"""发布页体检问题修正：对比度、点击区、字号收敛。"""
import re
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

# 1) dim 提亮（4.42 → 约 5.4）
s = s.replace("--dim:#6C7A8C;", "--dim:#7C8A9C;")

# 2) 导航链接点击区
s = s.replace(".nav-links{display:flex;gap:28px;font-size:14px;color:var(--muted)}",
              ".nav-links{display:flex;gap:8px;font-size:14px;color:var(--muted)}\n  .nav-links a{padding:9px 10px;border-radius:8px}\n  .nav-links a:hover{background:rgba(255,255,255,.05)}")

# 3) 字号收敛到 12/14/16/20/40/64
repl = {
    ".hero-meta{margin-top:28px;display:flex;gap:26px;font-size:13px;color:var(--dim);flex-wrap:wrap}":
        ".hero-meta{margin-top:28px;display:flex;gap:26px;font-size:14px;color:var(--dim);flex-wrap:wrap}",
    ".device-cap{margin-top:14px;font-size:12px;color:var(--dim);display:flex;justify-content:space-between}":
        ".device-cap{margin-top:14px;font-size:12px;color:var(--dim);display:flex;justify-content:space-between}",
    ".demo-name{font-size:18px;font-weight:600}": ".demo-name{font-size:20px;font-weight:600}",
    ".demo-meta{font-size:13px;color:var(--dim)}": ".demo-meta{font-size:14px;color:var(--dim)}",
    ".demo-note{grid-column:1/-1;font-size:13px;color:var(--dim);border-left:2px solid var(--accent-line);padding-left:14px;margin-top:6px}":
        ".demo-note{grid-column:1/-1;font-size:14px;color:var(--dim);border-left:2px solid var(--accent-line);padding-left:14px;margin-top:6px}",
    ".reason p{color:var(--muted);font-size:14.5px;line-height:1.7}":
        ".reason p{color:var(--muted);font-size:14px;line-height:1.7}",
    ".loop-step p{font-size:13.5px;color:var(--muted);line-height:1.65}":
        ".loop-step p{font-size:14px;color:var(--muted);line-height:1.65}",
    ".loop-foot{margin-top:34px;padding-top:22px;border-top:1px solid var(--line);font-size:13.5px;color:var(--dim)}":
        ".loop-foot{margin-top:34px;padding-top:22px;border-top:1px solid var(--line);font-size:14px;color:var(--dim)}",
    ".scene p{font-size:13.5px;color:var(--muted);line-height:1.7}":
        ".scene p{font-size:14px;color:var(--muted);line-height:1.7}",
    ".shot figcaption{padding:14px 18px;font-size:13px;color:var(--muted);display:flex;justify-content:space-between;gap:12px}":
        ".shot figcaption{padding:14px 18px;font-size:14px;color:var(--muted);display:flex;justify-content:space-between;gap:12px}",
    ".arch-cell p{font-size:13px;color:var(--muted);line-height:1.7}":
        ".arch-cell p{font-size:14px;color:var(--muted);line-height:1.7}",
    ".spec span{display:block;margin-top:6px;font-size:12.5px;color:var(--muted)}":
        ".spec span{display:block;margin-top:6px;font-size:12px;color:var(--muted)}",
    ".hw-item{font-size:13.5px;color:var(--muted)}": ".hw-item{font-size:14px;color:var(--muted)}",
    ".dl-card .sub{font-size:13.5px;color:var(--muted);min-height:44px}":
        ".dl-card .sub{font-size:14px;color:var(--muted);min-height:44px}",
    ".dl-meta{margin:22px 0;display:flex;flex-direction:column;gap:8px;font-size:13px;color:var(--dim)}":
        ".dl-meta{margin:22px 0;display:flex;flex-direction:column;gap:8px;font-size:14px;color:var(--dim)}",
    ".req{margin-top:26px;font-size:12.5px;color:var(--dim);line-height:1.9}":
        ".req{margin-top:26px;font-size:12px;color:var(--dim);line-height:1.9}",
    ".road-item p{font-size:13px;color:var(--muted)}": ".road-item p{font-size:14px;color:var(--muted)}",
    "footer{padding:60px 0 48px;border-top:1px solid var(--line);font-size:13px;color:var(--dim)}":
        "footer{padding:60px 0 48px;border-top:1px solid var(--line);font-size:14px;color:var(--dim)}",
    ".desc-note{font-size:13px}": ".desc-note{font-size:14px}",
}
for a, b in repl.items():
    if a in s:
        s = s.replace(a, b)
    else:
        print("未匹配:", a[:60])

p.write_text(s, encoding="utf-8")
print("patched")
