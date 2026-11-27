# -*- coding: utf-8 -*-
"""Agent-MusicEngine v2 验收：风格对比 / 高光窗口 / 整句呼吸 / 外部事件 / 节奏独立。"""
import sys

sys.path.insert(0, r"F:\Audio\jazzamb-v3")

from jazzamb.contracts import MusicalParams
from jazzamb.engine.lead import generate_lead, spotlight_windows, coverage_ratio, lead_density
from jazzamb.engine.rhythm import generate_rhythm_harmony
import jazzamb.mood.events as ev

BARS = 16


def make_params(style, energy, airiness, warmth, tension):
    bpm = round(130 + 15 * ((energy - 0.2) / 0.6)) if style == "us_swing" else round(105 + 19 * ((energy - 0.2) / 0.6))
    return MusicalParams(style=style, bpm=bpm, swing=0.66 if style == "us_swing" else 0.0,
                         density=round(0.2 + 0.6 * energy - 0.1 * airiness + 0.05 * tension, 4),
                         airiness=airiness, warmth=warmth, tension=tension, bars_per_segment=BARS)


def interval_stats(lead):
    ps = [n.pitch for n in sorted(lead, key=lambda x: x.beat)]
    ivs = [abs(ps[i + 1] - ps[i]) for i in range(len(ps) - 1)]
    if not ivs:
        return 0.0, 0.0, 0.0
    return (sum(1 for x in ivs if x <= 2) / len(ivs),
            sum(1 for x in ivs if x > 4) / len(ivs),
            sum(ivs) / len(ivs))


print("=" * 74)
print("1. 风格对比（16 小节，标注高光窗口小节范围）")
print("=" * 74)
for style in ("jp_club_jazz", "us_swing"):
    p = make_params(style, 0.5, 0.55, 0.6, 0.35)
    lead = generate_lead(p, BARS, seed=42)
    wins = spotlight_windows(BARS, p, seed=42)
    cov = coverage_ratio(lead, BARS)
    st, lp, av = interval_stats(lead)
    wtxt = ", ".join(f"小节{s + 1}-{e}" for s, e in wins) if wins else "无"
    print(f"\n[{style}] BPM={p.bpm} swing={p.swing}")
    print(f"  音符={len(lead)} 密度={lead_density(lead, BARS):.3f}/拍  覆盖={cov * 100:.1f}%  留白={(1 - cov) * 100:.1f}%")
    print(f"  音程: 级进(<=2){st * 100:.0f}%  大跳(>4){lp * 100:.0f}%  平均{av:.1f}半音")
    print(f"  高光窗口: {wtxt}")

print("\n" + "=" * 74)
print("2. 整句呼吸（2 小节单元：前半走句、后半留白）")
print("=" * 74)
p = make_params("jp_club_jazz", 0.5, 0.6, 0.6, 0.3)
lead = generate_lead(p, BARS, seed=7)
for u in range(0, BARS, 2):
    b0, b1 = u * 4, (u + 2) * 4
    seg = [n for n in lead if b0 <= n.beat < b1]
    cover = sum(n.duration for n in seg) / 8.0
    half1 = sum(n.duration for n in seg if n.beat < b0 + 4) / 4.0
    half2 = sum(n.duration for n in seg if n.beat >= b0 + 4) / 4.0
    print(f"  小节 {u + 1}-{u + 2}: 音符{len(seg):2d}  前半覆盖{half1 * 100:3.0f}%  后半覆盖{half2 * 100:3.0f}%  单元{cover * 100:3.0f}%")

print("\n" + "=" * 74)
print("3. 外部事件 → 参数偏移 → 生成变化（第二部分）")
print("=" * 74)
p = make_params("jp_club_jazz", 0.45, 0.55, 0.6, 0.3)

ev.reset_event_bus()
base = generate_lead(p, BARS, seed=3)
print(f"[baseline]  偏移={ev.current_event_offsets()}")
print(f"   覆盖={coverage_ratio(base, BARS) * 100:.1f}%  音符={len(base)}")

ev.reset_event_bus()
r_open = ev.handle_ambient_event(ev.AmbientEvent("window_opened", intensity=0.7, ttl_bars=4))
lead_open = generate_lead(p, BARS, seed=3)
print(f"\n[window_opened 0.7]  偏移={r_open['offsets']}")
print(f"   覆盖={coverage_ratio(lead_open, BARS) * 100:.1f}%  (airiness 升高 → 留白增大、覆盖应下降)")

ev.reset_event_bus()
r_inc = ev.handle_ambient_event(ev.AmbientEvent("people_increased", intensity=0.9, ttl_bars=4))
lead_inc = generate_lead(p, BARS, seed=3)
print(f"\n[people_increased 0.9]  偏移={r_inc['offsets']}")
print(f"   覆盖={coverage_ratio(lead_inc, BARS) * 100:.1f}%  音符={len(lead_inc)}  (触发高光窗口→开头小节更密)")

for _ in range(4):
    ev.tick_event_bus(1)
print(f"\n[4 小节 tick 后]  偏移={ev.current_event_offsets()}  (应全部归 0，平滑回落)")

print("\n" + "=" * 74)
print("4. 节奏独立（lead 为空时 rhythm/harmony 仍完整）")
print("=" * 74)
rh = generate_rhythm_harmony(p, 8)
covered = len(set(int(e.beat) for e in rh if e.bus in ("rhythm", "harmony")))
voices = {}
for e in rh:
    voices[e.voice] = voices.get(e.voice, 0) + 1
print(f"  rhythm 事件={len(rh)}  拍位覆盖={covered}/32  声部分布={voices}")

print("\nDONE")
