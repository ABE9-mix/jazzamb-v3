# -*- coding: utf-8 -*-
"""修 check_design 报的问题：行高溢出 / 最小字号 / 字号种类收敛。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")


def rep(old, new, count=1):
    global s
    assert old in s, "MISSING: " + old[:100]
    s = s.replace(old, new, count)


# 1) h1 行高：.9 → 1.12（避免字形溢出/上下行重叠）
rep("""  font-size:clamp(46px,min(6.1vw,9.8vh),92px);
  line-height:.9;font-weight:800;letter-spacing:-.045em;""",
"""  font-size:clamp(46px,min(6.1vw,9.8vh),92px);
  line-height:1.12;font-weight:800;letter-spacing:-.045em;""")

# 2) meta 数字行高 & 字号
rep("""  display:block;font-weight:800;font-size:clamp(34px,3.75vw,54px);line-height:.86;letter-spacing:-.05em;""",
"""  display:block;font-weight:800;font-size:clamp(34px,2.9vw,42px);line-height:1.12;letter-spacing:-.05em;""")

# 3) 小字号统一到 ≥12 并收敛字号层级
rep(".hero-topline b{font-size:13px;font-weight:800;", ".hero-topline b{font-size:12px;font-weight:800;")
rep("font-size:10.5px;font-weight:500;letter-spacing:.18em;text-transform:uppercase;color:var(--hero-ink-2)}",
    "font-size:12px;font-weight:500;letter-spacing:.18em;text-transform:uppercase;color:var(--hero-ink-2)}")
rep("""  font-family:var(--mono);font-size:11px;font-weight:500;line-height:1;
  letter-spacing:.18em;text-transform:uppercase;
  padding:5px 9px 4px;border-radius:2px;""",
"""  font-family:var(--mono);font-size:12px;font-weight:500;line-height:1;
  letter-spacing:.18em;text-transform:uppercase;
  padding:5px 9px 4px;border-radius:2px;""")
rep(".hero-amp-label .t{font-size:19px;font-weight:600;", ".hero-amp-label .t{font-size:20px;font-weight:600;")
rep("font-size:clamp(28px,3vw,44px);font-weight:800;letter-spacing:-.02em;line-height:1.08;",
    "font-size:clamp(28px,3vw,42px);font-weight:800;letter-spacing:-.02em;line-height:1.08;")
rep("""  display:block;max-width:32em;
  font-size:17px;font-weight:300;line-height:1.58;letter-spacing:.02em;""",
"""  display:block;max-width:32em;
  font-size:16px;font-weight:300;line-height:1.58;letter-spacing:.02em;""")
rep("""  display:flex;align-items:center;flex-wrap:wrap;gap:.45em;margin-top:2px;
  font-size:15px;font-weight:800;letter-spacing:.09em;line-height:1.3;color:var(--hero-ink);""",
"""  display:flex;align-items:center;flex-wrap:wrap;gap:.45em;margin-top:2px;
  font-size:14px;font-weight:800;letter-spacing:.09em;line-height:1.3;color:var(--hero-ink);""")
rep("""  height:52px;padding:0 26px;border-radius:999px;
  font-size:15px;font-weight:600;letter-spacing:.06em;line-height:1;white-space:nowrap;""",
"""  height:52px;padding:0 26px;border-radius:999px;
  font-size:14px;font-weight:600;letter-spacing:.06em;line-height:1;white-space:nowrap;""")
rep("""  counter-increment:stat;content:"0" counter(stat);
  font-family:var(--mono);font-size:10.5px;font-weight:500;line-height:1;letter-spacing:.18em;""",
"""  counter-increment:stat;content:"0" counter(stat);
  font-family:var(--mono);font-size:12px;font-weight:500;line-height:1;letter-spacing:.18em;""")

# 4) 矮窗口媒体查询：h1 收一档补偿行高
rep(".hero h1{font-size:clamp(44px,min(6.1vw,8.6vh),84px)}", ".hero h1{font-size:clamp(44px,min(6.1vw,8vh),84px)}")
rep(".hero-meta b{font-size:clamp(34px,3.1vw,46px)}", ".hero-meta b{font-size:clamp(34px,2.9vw,42px)}")

# 5) 手机端字号
rep(".hero-topline{gap:8px 10px;font-size:11px;letter-spacing:.14em}", ".hero-topline{gap:8px 10px;font-size:12px;letter-spacing:.12em}")
rep(".hero-meta>span::before{margin-bottom:7px;font-size:10px}", ".hero-meta>span::before{margin-bottom:7px;font-size:12px}")
rep(".hero-meta i{font-size:11.5px;letter-spacing:.02em;margin-top:6px}", ".hero-meta i{font-size:12px;letter-spacing:.02em;margin-top:6px}")
rep(".hero .btn{height:48px;padding:0 21px;font-size:15px}", ".hero .btn{height:48px;padding:0 21px;font-size:14px}")
rep(".hero .lede .say{font-size:15.5px;line-height:1.66;max-width:none}", ".hero .lede .say{font-size:16px;line-height:1.6;max-width:none}")

p.write_text(s, encoding="utf-8")
print("check_design fixes applied")
