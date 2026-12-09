# -*- coding: utf-8 -*-
"""按行删除 mock.js 里的父页面广播器（行号定位，缩进不敏感）。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\demo\mock.js")
lines = p.read_text(encoding="utf-8").splitlines(keepends=True)

start = next((i for i, l in enumerate(lines) if "向父页面" in l), None)
assert start is not None, "广播器注释未找到"
# 结束：下一个 "/* 调试 / 验收用" 行
end = next((i for i in range(start, len(lines)) if "调试 / 验收用" in lines[i]), None)
assert end is not None, "结束标记未找到"

del lines[start:end]
p.write_text("".join(lines), encoding="utf-8")
print(f"mock.js: 删除第 {start + 1}–{end} 行（广播器）")

s = p.read_text(encoding="utf-8")
print("  broadcastToParent:", "YES" if "broadcastToParent" in s else "no")
print("  juke-audio:", "YES" if "juke-audio" in s else "no")
