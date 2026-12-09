# -*- coding: utf-8 -*-
"""介绍页减描边：去掉卡片 1px 边框、虚线、分栏线，改用色阶与间距。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

pairs = [
    # 区块之间不再画线
    ("section{padding:132px 0;border-top:1px solid var(--line)}",
     "section{padding:132px 0}"),
    # 演示卡
    (".demo{background:var(--surface);border:1px solid var(--line);border-radius:var(--radius);",
     ".demo{background:var(--surface);border-radius:var(--radius);"),
    # 场景卡
    (".scene{border:1px solid var(--line);border-radius:var(--radius);",
     ".scene{border-radius:var(--radius);"),
    # 截图卡
    (".shot{border-radius:var(--radius);overflow:hidden;border:1px solid var(--line);background:var(--surface)}",
     ".shot{border-radius:var(--radius);overflow:hidden;background:var(--surface)}"),
    # 架构分栏
    (".arch{display:grid;grid-template-columns:repeat(4,1fr);gap:0;border:1px solid var(--line);border-radius:var(--radius);overflow:hidden}",
     ".arch{display:grid;grid-template-columns:repeat(4,1fr);gap:16px}"),
    (".arch-cell{padding:40px 32px;border-right:1px solid var(--line);background:var(--surface)}",
     ".arch-cell{padding:36px 30px;background:var(--surface);border-radius:var(--radius)}"),
    (".arch-cell:last-child{border-right:0}", ".arch-cell:last-child{}"),
    # 指标
    (".spec{background:var(--surface-2);border:1px solid var(--line);border-radius:12px;",
     ".spec{background:var(--surface-2);border-radius:12px;"),
    # 下载卡
    (".dl-card{border:1px solid var(--line);border-radius:var(--radius);",
     ".dl-card{border-radius:var(--radius);"),
    (".dl-card.primary{border-color:var(--accent-line);background:linear-gradient(180deg,var(--accent-soft),var(--surface) 60%)}",
     ".dl-card.primary{background:linear-gradient(180deg,var(--accent-soft),var(--surface) 60%);box-shadow:inset 0 0 0 1px color-mix(in srgb, var(--accent) 22%, transparent)}"),
    # 虚线行
    (".dl-meta div{display:flex;justify-content:space-between;gap:16px;border-bottom:1px dashed var(--line);padding-bottom:8px}",
     ".dl-meta div{display:flex;justify-content:space-between;gap:16px;padding-bottom:2px}"),
    # 路线图
    (".road{display:grid;grid-template-columns:repeat(4,1fr);gap:0;border-top:1px solid var(--line)}",
     ".road{display:grid;grid-template-columns:repeat(4,1fr);gap:16px}"),
    (".road-item{padding:34px 28px 0;border-right:1px solid var(--line)}",
     ".road-item{padding:28px 24px;background:var(--surface);border-radius:var(--radius)}"),
    (".road-item:last-child{border-right:0}", ".road-item:last-child{}"),
    # loop 卡
    (".loop-box{background:var(--surface);border:1px solid var(--line);border-radius:var(--radius);padding:60px 56px}",
     ".loop-box{background:var(--surface);border-radius:var(--radius);padding:60px 56px}"),
    # 分隔线：loop foot / reason 行
    (".loop-foot{margin-top:44px;padding-top:30px;border-top:1px solid var(--line);",
     ".loop-foot{margin-top:44px;padding-top:8px;"),
    (".reason{display:flex;gap:26px;padding:34px 0;border-bottom:1px solid var(--line)}",
     ".reason{display:flex;gap:26px;padding:34px 0}"),
    (".reason:last-child{border-bottom:0}", ".reason:last-child{}"),
    # 导航：保留模糊底，不画线
    ("header.nav{position:sticky;top:0;z-index:50;background:var(--nav-bg);backdrop-filter:blur(16px);border-bottom:1px solid var(--line)}",
     "header.nav{position:sticky;top:0;z-index:50;background:var(--nav-bg);backdrop-filter:blur(16px)}"),
    ("footer{padding:80px 0 64px;border-top:1px solid var(--line);",
     "footer{padding:80px 0 64px;"),
    # demo note 左侧竖线也去掉
    (".demo-note{grid-column:1/-1;font-size:14px;color:var(--dim);border-left:2px solid var(--accent-line);padding-left:20px;margin-top:12px;line-height:1.95;max-width:46em}",
     ".demo-note{grid-column:1/-1;font-size:14px;color:var(--dim);padding-left:0;margin-top:12px;line-height:1.95;max-width:46em}"),
]
missing = []
for a, b in pairs:
    if a in s:
        s = s.replace(a, b)
    else:
        missing.append(a[:60])

p.write_text(s, encoding="utf-8")
print("已替换", len(pairs) - len(missing), "处；未匹配", len(missing))
for m in missing:
    print("  未匹配:", m)
