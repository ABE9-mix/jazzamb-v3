# -*- coding: utf-8 -*-
"""诊断：Transformer 生成结果的 pretty_midi 轨道结构，定位真正的 lead 轨。"""
from __future__ import annotations
import sys, io
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
for _s in (sys.stdout, sys.stderr):
    try: _s.reconfigure(encoding="utf-8")
    except Exception: pass

import numpy as np
import pretty_midi
from jazzamb.contracts import MusicalParams
from jazzamb.engine.transformer_backend import TransformerBackend

params = MusicalParams(style="jp_club_jazz", bpm=112, swing=0.0, density=0.50,
                       airiness=0.55, warmth=0.60, tension=0.30)
b = TransformerBackend.instance()
from jazzamb.engine.rhythm import generate_rhythm_harmony
from jazzamb.engine.lead import generate_lead
prompt_events = generate_rhythm_harmony(params, 2) + generate_lead(params, 2, seed=7)
data = b._events_to_midi(prompt_events, params.bpm)
score = b.MIDI.midi2score(data)
tokens = np.asarray(b.tokenizer.tokenize(score))
if tokens.ndim == 1: tokens = tokens[None, :]
torch = b.torch
torch.manual_seed(101)
out = b.model.generate(prompt=tokens, max_len=len(tokens)+8*16, temp=0.887, top_p=0.90, top_k=20)
seq = out[0] if out.ndim == 3 else out
score2 = b.tokenizer.detokenize(seq)
data2 = b.MIDI.score2midi(score2)
pm = pretty_midi.PrettyMIDI(io.BytesIO(data2))
print("n_instruments=", len(pm.instruments), "tempo=", pm.get_tempo_changes())
spb = 60.0/params.bpm
for i, inst in enumerate(pm.instruments):
    ps = [n.pitch for n in inst.notes]
    if not ps:
        print(f"[{i}] program={inst.program} drum={inst.is_drum} name={inst.name!r} EMPTY")
        continue
    sim = {}
    for n in inst.notes:
        sim[round(n.start/spb,3)] = sim.get(round(n.start/spb,3),0)+1
    maxsim = max(sim.values())
    print(f"[{i}] program={inst.program} drum={inst.is_drum} name={inst.name!r} "
          f"n={len(ps)} range={min(ps)}-{max(ps)} mean={sum(ps)/len(ps):.1f} maxsimul={maxsim}")
