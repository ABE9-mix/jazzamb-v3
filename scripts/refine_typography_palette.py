# -*- coding: utf-8 -*-
"""排版构成 + 配色克制：主要灰色，强调色只留给图标与重要按钮；文字区块重排。"""
import re
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

def rep(old, new, count=1):
    global s
    assert old in s, "missing: " + old[:80]
    s = s.replace(old, new, count)

# ---------------------------------------------------------------- 1. 配色：强调色只留给图标 / 重要按钮
rep(".eyebrow{font-size:12px;letter-spacing:.24em;text-transform:uppercase;color:var(--accent);font-weight:500}",
    ".eyebrow{font-size:12px;letter-spacing:.24em;text-transform:uppercase;color:var(--dim);font-weight:500}")

rep(".hero h1 em{font-style:normal;color:var(--accent)}",
    ".hero h1 em{font-style:normal;color:inherit}")

rep(".theme-toggle:hover{color:var(--text);border-color:var(--accent-line);background:var(--accent-soft)}",
    ".theme-toggle:hover{color:var(--text);border-color:var(--line-strong);background:var(--surface-2)}")

rep(".btn-ghost:hover{background:var(--accent-soft)}", ".btn-ghost:hover{background:var(--surface-3)}")

rep(".reason .num{font-family:var(--mono);font-size:12px;color:var(--accent);padding-top:6px;width:30px;flex:none}",
    ".reason .num{font-family:var(--mono);font-size:12px;color:var(--dim);padding-top:6px;width:30px;flex:none}")

rep(".loop-step .k{font-family:var(--mono);font-size:12px;color:var(--accent);letter-spacing:.14em}",
    ".loop-step .k{font-family:var(--mono);font-size:12px;color:var(--dim);letter-spacing:.14em}")

rep(".arch-cell .n{font-family:var(--mono);font-size:12px;color:var(--accent)}",
    ".arch-cell .n{font-family:var(--mono);font-size:12px;color:var(--dim)}")

rep(".spec b{display:block;font-size:28px;font-weight:600;letter-spacing:-.02em;color:var(--accent);line-height:1.2}",
    ".spec b{display:block;font-size:28px;font-weight:600;letter-spacing:-.02em;color:var(--text);line-height:1.2}")

rep(".road-item .v{font-family:var(--mono);font-size:12px;color:var(--accent)}",
    ".road-item .v{font-family:var(--mono);font-size:12px;color:var(--dim)}")

rep(".dl-card.primary{background:linear-gradient(180deg,var(--accent-soft),var(--surface) 60%);box-shadow:inset 0 0 0 1px color-mix(in srgb, var(--accent) 22%, transparent)}",
    ".dl-card.primary{background:var(--surface-2)}")

rep(".road-item.done h4::after{content:\"DONE\";font-size:12px;letter-spacing:.1em;color:#2F7A52;background:rgba(62,158,108,.14);border:0;border-radius:4px;padding:2px 7px;margin-left:10px;vertical-align:middle;font-weight:500}",
    ".road-item.done h4::after{content:\"DONE\";font-size:12px;letter-spacing:.1em;color:var(--dim);background:var(--surface-3);border:0;border-radius:4px;padding:2px 7px;margin-left:10px;vertical-align:middle;font-weight:500}")
rep(".road-item.done h4::after{color:#2F7A52;border-color:rgba(47,122,82,.45)}\n", "")

rep(".demo-open{color:var(--accent);white-space:nowrap}",
    ".demo-open{color:var(--text);white-space:nowrap;text-decoration:underline;text-decoration-color:var(--line-strong);text-underline-offset:4px}\n  .demo-open:hover{text-decoration-color:var(--accent)}")

# 内联强调色链接 → 正文色 + 下划线
s = s.replace('style="color:var(--accent)"', 'style="color:var(--text);text-decoration:underline;text-underline-offset:3px"')

# 硬件 CMF 列表的虚线分隔去掉（不喜欢线性装饰）
s = s.replace('border-bottom:1px dashed var(--line);padding-bottom:8px', 'padding-bottom:8px')

# ---------------------------------------------------------------- 2. 文字排版构成
rep("section{padding:132px 0}", "section{padding:112px 0}")

rep(".sec-head{display:flex;justify-content:space-between;align-items:flex-end;gap:72px;margin-bottom:76px}",
    ".sec-head{display:grid;grid-template-columns:minmax(0,1.24fr) minmax(0,.76fr);align-items:end;column-gap:72px;margin-bottom:60px}\n  .sec-head>div{padding-bottom:4px}")

rep(".sec-head h2{font-size:42px;line-height:1.24;letter-spacing:-.02em;font-weight:600;max-width:15em;text-wrap:balance}",
    ".sec-head h2{font-size:42px;line-height:1.18;letter-spacing:-.022em;font-weight:600;max-width:12.5em;text-wrap:balance}")

rep(".sec-head p{max-width:29em;color:var(--muted);font-size:16px;line-height:1.95}",
    ".sec-head p{max-width:26em;justify-self:end;color:var(--muted);font-size:16px;line-height:1.9;text-wrap:pretty}")

rep(".reason{display:flex;gap:26px;padding:34px 0}",
    ".reason{display:flex;gap:26px;padding:30px 0}")
rep(".reason:last-child{}", ".reason:first-child{padding-top:0}\n  .reason:last-child{padding-bottom:0}")

rep(".loop-box{background:var(--surface);border-radius:var(--radius);padding:60px 56px}",
    ".loop-box{background:var(--surface);border-radius:var(--radius);padding:52px 52px}")
rep(".loop-step h4{font-size:20px;margin:14px 0 10px;font-weight:500}",
    ".loop-step h4{font-size:20px;margin:14px 0 10px;font-weight:500;letter-spacing:-.01em}")

rep(".scene{border-radius:var(--radius);padding:36px 30px;background:linear-gradient(180deg,var(--surface),transparent)}",
    ".scene{border-radius:var(--radius);padding:34px 30px 30px;background:linear-gradient(180deg,var(--surface),transparent)}")

rep(".shot figcaption{padding:18px 22px;font-size:14px;color:var(--muted);display:flex;justify-content:space-between;gap:14px;line-height:1.7}",
    ".shot figcaption{padding:18px 22px;font-size:14px;color:var(--muted);display:flex;justify-content:space-between;gap:14px;line-height:1.7}\n  .shot figcaption span{order:-1}")

rep(".spec{background:var(--surface-2);border-radius:12px;padding:26px 22px}",
    ".spec{background:var(--surface-2);border-radius:12px;padding:24px 22px 22px}")
rep(".spec span{display:block;margin-top:10px;font-size:12px;color:var(--muted);line-height:1.7}",
    ".spec span{display:block;margin-top:10px;font-size:12px;color:var(--muted);line-height:1.65}")

rep(".hw-list{display:grid;grid-template-columns:1fr 1fr;gap:20px 32px;margin-top:34px}",
    ".hw-list{display:grid;grid-template-columns:1fr 1fr;gap:22px 32px;margin-top:36px}")

rep(".dl-card{border-radius:var(--radius);padding:46px 42px;background:var(--surface);display:flex;flex-direction:column}",
    ".dl-card{border-radius:var(--radius);padding:44px 40px;background:var(--surface);display:flex;flex-direction:column}")

rep(".road-item{padding:28px 24px;background:var(--surface);border-radius:var(--radius)}",
    ".road-item{padding:28px 24px 26px;background:var(--surface);border-radius:var(--radius)}")
rep(".road-item h4{font-size:20px;margin:14px 0 8px;font-weight:500}",
    ".road-item h4{font-size:20px;margin:14px 0 8px;font-weight:500;letter-spacing:-.01em}")

# 理念区左栏粘滞（宽屏）
sticky = "\n  @media(min-width:1081px){\n    .concept>div:first-child{position:sticky;top:116px}\n  }\n"
anchor = "  /* ---------- loop ---------- */"
assert anchor in s
s = s.replace(anchor, sticky + anchor, 1)

# ---------------------------------------------------------------- 3. eyebrow 编号
pairs = [
    ("Live demo", "01 / Live demo"), ("Why jazz", "02 / Why jazz"), ("The loop", "03 / The loop"),
    ("Scenarios", "04 / Scenarios"), ("Interface", "05 / Interface"), ("Engine", "06 / Engine"),
    ("Hardware concept", "07 / Hardware concept"), ("Download", "08 / Download"), ("Roadmap", "09 / Roadmap"),
]
for old, new in pairs:
    rep(f'<div class="eyebrow">{old}</div>', f'<div class="eyebrow">{new}</div>')

# ---------------------------------------------------------------- 4. 页脚图标统一为 SVG
old_foot = '<div class="brand" style="margin-bottom:10px"><span class="mark">J</span> Juke</div>'
svg_icon = ('<svg viewBox="0 0 24 24" aria-hidden="true">'
            '<path fill="currentColor" fill-opacity=".4" d="M12 1A11 11 0 1 1 12 23A11 11 0 1 1 12 1Z"/>'
            '<path fill="currentColor" transform="translate(24 0) scale(-1 1)" d="M4,2A1,1 0 0,0 3,3A1,1 0 0,0 4,4A3,3 0 0,1 7,7V8.66L7,15.5C7,19.1 9.9,22 13.5,22C17.1,22 20,19.1 20,15.5V13A1,1 0 0,0 21,12A1,1 0 0,0 20,11H14A1,1 0 0,0 13,12A1,1 0 0,0 14,13V15A1,1 0 0,1 13,16A1,1 0 0,1 12,15V11A1,1 0 0,0 13,10A1,1 0 0,0 12,9V8A1,1 0 0,0 13,7A1,1 0 0,0 12,6V5.5A3.5,3.5 0 0,0 8.5,2H4Z"/>'
            '</svg>')
assert old_foot in s
s = s.replace(old_foot, f'<div class="brand" style="margin-bottom:10px"><span class="mark" aria-hidden="true">{svg_icon}</span> Juke</div>', 1)

p.write_text(s, encoding="utf-8")
print("typography + palette patch applied")
