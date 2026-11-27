# -*- coding: utf-8 -*-
"""场景预设验收：生成 evening_dining(jp/us) + late_night_unwinding + gathering_lively。

输出每个样本的：场景名 / 生效参数 / 高光窗口小节 / 留白比例 / 戏剧留白转折点 / WAV 路径。
"""
import json
import sys

sys.path.insert(0, r"F:\Audio\jazzamb-v3")

from jazzamb.mood.scenarios import SCENARIOS, scenario_to_params
from jazzamb.engine.lead import generate_lead, spotlight_windows, coverage_ratio, lead_density
from jazzamb.engine.rhythm import generate_rhythm_harmony
from jazzamb.output.render import render_note_events

BARS = 16
SEED = 42

CASES = [
    ("evening_dining", "jp_club_jazz"),
    ("evening_dining", "us_swing"),
    ("late_night_unwinding", "jp_club_jazz"),
    ("gathering_lively", "us_swing"),
]

summary = []

for name, style in CASES:
    sc = SCENARIOS[name]
    p = scenario_to_params(name, style=style)
    wins = spotlight_windows(BARS, p, seed=SEED, bias=sc.spotlight_bias)
    lead = generate_lead(p, BARS, seed=SEED, spotlight_bias=sc.spotlight_bias)
    cov = coverage_ratio(lead, BARS)
    dens = lead_density(lead, BARS)

    # 戏剧留白：相邻音符之间的长间隔（>=1.5 拍）
    starts = sorted((n.beat, n.duration) for n in lead)
    gaps = []
    for i in range(len(starts) - 1):
        end = starts[i][0] + starts[i][1]
        gap = starts[i + 1][0] - end
        if gap >= 1.5:
            gaps.append((round(starts[i][0] / 4 + 1, 1), round(gap, 2)))

    events = generate_rhythm_harmony(p, BARS) + lead
    out = rf"F:\Audio\jazzamb-v3\data\segments\scene_{name}_{style}.wav"
    r = render_note_events(events, p, out, bars=BARS, source="scenario")

    item = dict(
        scenario=name, label=sc.label, style=style,
        bpm=p.bpm, swing=p.swing,
        density=round(p.density, 3), airiness=round(p.airiness, 3),
        warmth=round(p.warmth, 3), tension=round(p.tension, 3),
        target=sc.target,
        lead_notes=len(lead), lead_density=round(dens, 3),
        rest_ratio=round(1 - cov, 3),
        spotlight_bars=[f"{s + 1}-{e}" for s, e in wins],
        dramatic_rests=gaps[:6],
        wav=out,
        duration=r.total_seconds,
        tail_silence_ms=round(r.tail_silence_seconds * 1000, 1),
    )
    summary.append(item)

    print(f"\n[{name} / {style}]  {sc.label}")
    print(f"  BPM={p.bpm} swing={p.swing} density={p.density:.2f} airiness={p.airiness:.2f} "
          f"warmth={p.warmth:.2f} tension={p.tension:.2f}")
    print(f"  lead 音符={len(lead)} 密度={dens:.3f}/拍 留白={1 - cov:.1%}")
    print(f"  高光窗口: {', '.join(item['spotlight_bars']) or '无'}")
    print(f"  戏剧留白(小节@拍, 长度): {gaps[:6]}")
    print(f"  -> {out}  ({r.total_seconds:.1f}s, 尾部静音 {r.tail_silence_seconds * 1000:.1f}ms)")

out_json = r"F:\Audio\jazzamb-v3\data\segments\scene_summary.json"
with open(out_json, "w", encoding="utf-8") as f:
    json.dump(summary, f, ensure_ascii=False, indent=2)
print(f"\n摘要已写入: {out_json}")
