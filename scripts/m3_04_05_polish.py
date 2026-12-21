# -*- coding: utf-8 -*-
"""04/05 留白调整 + 去掉 loop-ico 背景 + loop-step 统一内边距 + 删除 06 硬件概念段。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

# ---------------------------------------------------------------- 1) 删除 06 硬件概念段
i = s.find("  <!-- 06 · 硬件概念 -->")
j = s.find("  <!-- 07 · 下载 -->")
assert i != -1 and j > i
s = s[:i] + s[j:]
s = s.replace("  <!-- 07 · 下载 -->", "  <!-- 06 · 下载 -->", 1)
s = s.replace('<span class="eyebrow-badge">07</span><span>下载</span>', '<span class="eyebrow-badge">06</span><span>下载</span>', 1)


def rep(old, new, count=1):
    global s
    assert old in s, "MISSING: " + old[:110]
    s = s.replace(old, new, count)


# ---------------------------------------------------------------- 2) CSS
rep(".section{position:relative;padding:clamp(72px,8vw,112px) 0;",
    ".section{position:relative;padding:clamp(88px,9vw,128px) 0;")
rep("  margin-bottom:clamp(40px,4.5vw,56px);\n}",
    "  margin-bottom:clamp(52px,5.6vw,76px);\n}")

rep(".loop{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:var(--sp-4)}",
    ".loop{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:var(--sp-5)}")
rep("  display:flex;flex-direction:column;padding:var(--sp-6);border-radius:var(--shape-xl);",
    "  display:flex;flex-direction:column;padding:28px;border-radius:var(--shape-xl);")
rep(".loop-head{display:flex;align-items:center;justify-content:space-between;gap:var(--sp-3);margin-bottom:var(--sp-5)}",
    ".loop-head{display:flex;align-items:center;justify-content:space-between;gap:var(--sp-3);margin-bottom:var(--sp-6)}")

# loop-ico：去掉独立背景方块，只留图标
rep(""".loop-ico{
  display:grid;place-items:center;width:40px;height:40px;border-radius:var(--shape-md);flex:none;
  background:var(--md-primary-container);color:var(--md-on-primary-container);
}
.loop-ico .icon{width:22px;height:22px}""",
""".loop-ico{display:inline-flex;align-items:center;justify-content:center;flex:none;color:var(--md-on-surface-variant)}
.loop-ico .icon{width:24px;height:24px}""")

rep("  margin-top:var(--sp-4);padding:28px;border-radius:var(--shape-2xl);",
    "  margin-top:var(--sp-5);padding:32px;border-radius:var(--shape-2xl);")
rep(".engine{margin-top:clamp(48px,5vw,72px)}", ".engine{margin-top:clamp(64px,6.4vw,96px)}")
rep("column-gap:var(--gap);align-items:end;\n  margin-bottom:var(--sp-6);\n}\n.engine-head .eng-title",
    "column-gap:var(--gap);align-items:end;\n  margin-bottom:var(--sp-7);\n}\n.engine-head .eng-title")
rep(".layers{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:var(--sp-4)}",
    ".layers{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:var(--sp-5)}")
rep(".layer{padding:var(--sp-6);border-radius:var(--shape-xl);", ".layer{padding:28px;border-radius:var(--shape-xl);")
rep(".stats{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:var(--sp-3);margin-top:var(--sp-4)}",
    ".stats{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:var(--sp-4);margin-top:var(--sp-5)}")
rep(".stat{padding:var(--sp-5);border-radius:var(--shape-lg);", ".stat{padding:var(--sp-6);border-radius:var(--shape-lg);")

rep(".scene-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:var(--sp-3)}",
    ".scene-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:var(--sp-5)}")
rep(".scene-card{padding:var(--sp-5);border-radius:var(--shape-xl);", ".scene-card{padding:28px;border-radius:var(--shape-xl);")
rep(".scene-card-head{display:flex;align-items:center;gap:10px;margin-bottom:var(--sp-2)}",
    ".scene-card-head{display:flex;align-items:center;gap:10px;margin-bottom:var(--sp-3)}")
rep(".scene-card > p{font-size:var(--fs-14);line-height:1.65;color:var(--md-on-surface-variant);margin-bottom:var(--sp-4)}",
    ".scene-card > p{font-size:var(--fs-14);line-height:1.65;color:var(--md-on-surface-variant);margin-bottom:var(--sp-5)}")
rep(".block-note{font-size:var(--fs-16);line-height:1.65;color:var(--md-on-surface-variant);max-width:32em;margin-bottom:var(--sp-5)}",
    ".block-note{font-size:var(--fs-16);line-height:1.65;color:var(--md-on-surface-variant);max-width:32em;margin-bottom:var(--sp-6)}")
rep(".block-head--gap{margin-top:var(--sp-8)}", ".block-head--gap{margin-top:56px}")

p.write_text(s, encoding="utf-8")
print("removed hardware; spacing + loop-ico + loop-step padding adjusted")
