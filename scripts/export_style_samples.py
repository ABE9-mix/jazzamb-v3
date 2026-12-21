# -*- coding: utf-8 -*-
"""导出 8 个风格的 32 小节试听 WAV（RAG 全流程：rhythm_harmony + lead）。

用法：python scripts\export_style_samples.py
输出：data\segments\style_pack\<style>_32bars.wav
"""
from __future__ import annotations

import dataclasses
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from jazzamb.mood.scenarios import scenario_to_params
from jazzamb.mood.style_registry import ALL_STYLES
from jazzamb.engine.lead import generate_lead
from jazzamb.engine.rhythm import generate_rhythm_harmony
from jazzamb.output.render import render_note_events

OUT = os.path.join(ROOT, "data", "segments", "style_pack")
BARS = 32
SEED = 42


def main() -> int:
    os.makedirs(OUT, exist_ok=True)
    for style in ALL_STYLES:
        p = scenario_to_params("evening_dining", style=style)
        p = dataclasses.replace(p, bars_per_segment=BARS)
        events = list(generate_rhythm_harmony(p, BARS)) + list(generate_lead(p, BARS, seed=SEED))
        # 排序（render_note_events 会 normalize）
        out = os.path.join(OUT, f"{style}_32bars.wav")
        r = render_note_events(events, p, out, bars=BARS, source="rag_style_pack")
        print(f"{style:16s} bpm={p.bpm:3d} swing={p.swing:.2f} "
              f"events={len(events):4d} dur={r.total_seconds:.1f}s peak={r.peak:.2f} -> {out}")
    print("DONE", OUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
