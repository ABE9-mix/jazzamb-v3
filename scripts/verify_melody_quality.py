# -*- coding: utf-8 -*-
"""旋律质量对比验收：优化前 vs 优化后（jp_club_jazz / us_swing）。

输出指标：音高区间、强拍和弦契合度、留白率、平均时值、动机重复次数。
输出 WAV：每风格 before/after 两条（rhythm + lead 混音），可直接试听。
"""
import os
import sys

sys.path.insert(0, r"F:\Audio\jazzamb-v3")

import pretty_midi
import subprocess

from jazzamb.mood.scenarios import scenario_to_params
from jazzamb.engine.lead import generate_lead
from jazzamb.engine.rhythm import generate_rhythm_harmony
from jazzamb.engine.melody_polish import MelodyPolisher
from jazzamb.output.render import FLUIDSYNTH_EXE, SOUNDFONT_PATH, read_wav, write_wav

OUT = r"F:\Audio\jazzamb-v3\data\segments\melody"
os.makedirs(OUT, exist_ok=True)
BARS = 8
SEED = 20261128

PROG = {"drums": (0, True), "bass": (32, False), "comp": (0, False), "pad": (89, False), "lead": (66, False)}


def render_mix(events, bpm, path):
    pm = pretty_midi.PrettyMIDI(initial_tempo=bpm, resolution=480)
    spb = 60.0 / bpm
    grouped = {}
    for e in events:
        grouped.setdefault(e.voice, []).append(e)
    for voice, evs in grouped.items():
        pr, isdrum = PROG.get(voice, (0, False))
        inst = pretty_midi.Instrument(program=pr, is_drum=isdrum, name=voice)
        for e in evs:
            s = max(0.0, e.beat * spb)
            en = max(s + 0.05, (e.beat + e.duration) * spb)
            inst.notes.append(pretty_midi.Note(velocity=int(max(1, min(127, e.velocity))),
                                               pitch=int(e.pitch), start=float(s), end=float(en)))
        pm.instruments.append(inst)
    mid = path[:-4] + ".mid"
    pm.write(mid)
    subprocess.run([FLUIDSYNTH_EXE, "-i", "-F", path, "-r", "44100", "-g", "0.8",
                    SOUNDFONT_PATH, mid], capture_output=True, text=True, timeout=120)
    return path, mid


def run_style(style):
    p = scenario_to_params("evening_dining", style=style)
    p.bars_per_segment = BARS
    rhythm = generate_rhythm_harmony(p, BARS)
    raw = generate_lead(p, BARS, seed=SEED)
    pol = MelodyPolisher(p, BARS, seed=SEED)
    before = pol.stats(raw)
    polished = pol.process(raw)
    after = pol.stats(polished)

    print(f"\n[{style}] 优化前 vs 优化后")
    print(f"  {'指标':<16}{'优化前':<12}{'优化后':<12}")
    for k, label in (("notes", "音符数"), ("pitch_min", "最低音"), ("pitch_max", "最高音"),
                     ("strong_hit_rate", "强拍和弦契合度"), ("rest_ratio", "留白率"),
                     ("avg_duration", "平均时值(拍)"), ("motif_repeats", "动机重复次数")):
        print(f"  {label:<16}{str(before[k]):<12}{str(after[k]):<12}")

    b_path, b_mid = render_mix(rhythm + raw, p.bpm, os.path.join(OUT, f"{style}_before.wav"))
    a_path, a_mid = render_mix(rhythm + polished, p.bpm, os.path.join(OUT, f"{style}_after.wav"))
    print(f"  试听: {b_path}")
    print(f"        {a_path}")
    return dict(style=style, before=before, after=after, before_wav=b_path, after_wav=a_path,
                before_mid=b_mid, after_mid=a_mid)


if __name__ == "__main__":
    print("=" * 78)
    print(f"旋律质量验收：{BARS} 小节 / seed={SEED} / 优化前 vs 优化后")
    print("=" * 78)
    results = [run_style(s) for s in ("jp_club_jazz", "us_swing")]
    print("\n" + "=" * 78)
    ok = True
    for r in results:
        b, a = r["before"], r["after"]
        if a["strong_hit_rate"] < b["strong_hit_rate"]:
            ok = False
            print(f"  [FAIL] {r['style']} 强拍契合度下降: {b['strong_hit_rate']} -> {a['strong_hit_rate']}")
        if a["rest_ratio"] < b["rest_ratio"] - 0.15:
            ok = False
            print(f"  [FAIL] {r['style']} 留白率下降过多: {b['rest_ratio']} -> {a['rest_ratio']}")
        if a["motif_repeats"] < b["motif_repeats"]:
            ok = False
            print(f"  [FAIL] {r['style']} 动机重复减少: {b['motif_repeats']} -> {a['motif_repeats']}")
    print(f"RESULT: {'ALL PASS' if ok else 'FAIL'}")
    print("=" * 78)
    raise SystemExit(0 if ok else 1)
