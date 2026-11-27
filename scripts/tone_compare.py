# -*- coding: utf-8 -*-
"""lead 音色对比：同一段音乐，lead 分别用不同 GM 音色渲染，供听感挑选。"""
import os
import subprocess
import sys

sys.path.insert(0, r"F:\Audio\jazzamb-v3")
import pretty_midi

from jazzamb.mood.scenarios import scenario_to_params
from jazzamb.engine.rhythm import generate_rhythm_harmony
from jazzamb.engine.lead import generate_lead
from jazzamb.output.render import FLUIDSYNTH_EXE, SOUNDFONT_PATH

OUT = r"F:\Audio\jazzamb-v3\data\segments"
os.makedirs(OUT, exist_ok=True)

p = scenario_to_params("evening_dining", style="jp_club_jazz")
bars = 8
rh = generate_rhythm_harmony(p, bars)
lead = generate_lead(p, bars, seed=7)

# lead 候选音色（GM program）
TONES = [
    ("tenor_sax_66", 66, "Tenor Sax（当前）"),
    ("alto_sax_65", 65, "Alto Sax 中音萨克斯"),
    ("rhodes_ep_4", 4, "Rhodes 电钢琴（日系现代常用）"),
    ("vibraphone_11", 11, "Vibraphone 颤音琴"),
    ("flute_73", 73, "Flute 长笛"),
    ("muted_guitar_28", 28, "Muted Electric Guitar 闷音电吉他"),
]

PROG_MAP = {"drums": (0, True), "bass": (32, False), "comp": (0, False), "pad": (89, False)}


def render(lead_program, out_wav):
    pm = pretty_midi.PrettyMIDI(initial_tempo=p.bpm, resolution=480)
    spb = 60.0 / p.bpm
    grouped = {}
    for e in (rh + lead):
        grouped.setdefault(e.voice, []).append(e)
    for voice, evs in grouped.items():
        if voice == "lead":
            pr, isdrum = lead_program, False
        else:
            pr, isdrum = PROG_MAP.get(voice, (0, False))
        inst = pretty_midi.Instrument(program=pr, is_drum=isdrum, name=voice)
        for e in evs:
            s = max(0.0, e.beat * spb)
            en = max(s + 0.05, (e.beat + e.duration) * spb)
            inst.notes.append(pretty_midi.Note(velocity=int(e.velocity), pitch=int(e.pitch),
                                               start=float(s), end=float(en)))
        pm.instruments.append(inst)
    mid = out_wav[:-4] + ".mid"
    pm.write(mid)
    subprocess.run([FLUIDSYNTH_EXE, "-i", "-F", out_wav, "-r", "44100", "-g", "0.8",
                    SOUNDFONT_PATH, mid], capture_output=True, text=True, timeout=120)


print("生成 lead 音色对比（同一段 8 小节旋律）：")
for name, prog, desc in TONES:
    out = os.path.join(OUT, f"tone_{name}.wav")
    render(prog, out)
    print(f"  program {prog:>2}  {desc:<28} -> tone_{name}.wav")
print("\n全部生成在 data/segments/ 下，双击试听。")
