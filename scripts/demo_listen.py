# -*- coding: utf-8 -*-
"""生成两风格试听 WAV（含高光窗口位置），供人工听感对比。"""
import sys

sys.path.insert(0, r"F:\Audio\jazzamb-v3")

from jazzamb.contracts import MusicalParams
from jazzamb.output.render import render_segment
from jazzamb.engine.lead import spotlight_windows


def make_params(style, energy, airiness, warmth, tension):
    bpm = round(130 + 15 * ((energy - 0.2) / 0.6)) if style == "us_swing" else round(105 + 19 * ((energy - 0.2) / 0.6))
    return MusicalParams(style=style, bpm=bpm, swing=0.66 if style == "us_swing" else 0.0,
                         density=round(0.2 + 0.6 * energy - 0.1 * airiness + 0.05 * tension, 4),
                         airiness=airiness, warmth=warmth, tension=tension, bars_per_segment=16)


if __name__ == "__main__":
    for style in ("jp_club_jazz", "us_swing"):
        p = make_params(style, 0.5, 0.5, 0.6, 0.35)
        wins = spotlight_windows(16, p, seed=42)
        wtxt = ", ".join(f"小节{s + 1}-{e}" for s, e in wins) if wins else "无"
        out = rf"F:\Audio\jazzamb-v3\data\segments\demo_{style}.wav"
        r = render_segment(p, bars=16, out_path=out, seed=42, verbose=False)
        print(f"{style}: {r.total_seconds:.1f}s  尾部静音={r.tail_silence_seconds * 1000:.1f}ms  "
              f"高光窗口={wtxt}  -> {out}")
