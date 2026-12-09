# -*- coding: utf-8 -*-
"""清掉已废弃的 .live* 样式（演示改用 iframe）。"""
import re
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
lines = p.read_text(encoding="utf-8").splitlines(keepends=True)

out = []
skip = False
removed = 0
for ln in lines:
    stripped = ln.strip()
    if stripped.startswith(".live") or stripped.startswith("#liveSpectrum"):
        skip = True
    if skip:
        removed += 1
        # 一条规则结束：行尾是 } 或 } 后面跟内容
        if stripped.endswith("}") and (stripped.count("{") <= stripped.count("}")):
            skip = False
        continue
    out.append(ln)

p.write_text("".join(out), encoding="utf-8")
print("removed lines:", removed)
left = [l.strip() for l in out if l.strip().startswith(".live") or "#liveSpectrum" in l]
print("leftover:", left)
