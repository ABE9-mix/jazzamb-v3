# -*- coding: utf-8 -*-
"""测试：只用 2 小节 lead 作 prompt，让模型续写单声部旋律是否可行。"""
from __future__ import annotations
import io, json, sys, random
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path: sys.path.insert(0, str(ROOT))
for _s in (sys.stdout, sys.stderr):
    try: _s.reconfigure(encoding="utf-8")
    except Exception: pass
import numpy as np, pretty_midi, statistics
from jazzamb.contracts import MusicalParams
from jazzamb.engine.transformer_backend import TransformerBackend

CASES = [
    ("jp101", MusicalParams(style="jp_club_jazz", bpm=112, swing=0.0, density=0.50, airiness=0.55, warmth=0.6, tension=0.30), 101),
    ("us404", MusicalParams(style="us_swing", bpm=138, swing=0.66, density=0.55, airiness=0.50, warmth=0.6, tension=0.30), 404),
]

b = TransformerBackend.instance()
print("[load]", b.load_info, flush=True)
from jazzamb.engine.lead import generate_lead

for name, params, seed in CASES:
    prompt = generate_lead(params, 2, seed=7)
    data = b._events_to_midi(prompt, params.bpm)
    score = b.MIDI.midi2score(data)
    tok = np.asarray(b.tokenizer.tokenize(score))
    if tok.ndim == 1: tok = tok[None, :]
    energy = max(0.0, min(1.0, (params.density-0.2)/0.6))
    temp = max(0.82, min(0.98, round(0.82+0.16*(0.6*energy+0.4*params.tension),3)))
    random.seed(seed); np.random.seed(seed); b.torch.manual_seed(seed)
    out = b.model.generate(prompt=tok, max_len=len(tok)+128, temp=temp, top_p=0.90, top_k=20)
    seq = out[0] if out.ndim==3 else out
    data2 = b.MIDI.score2midi(b.tokenizer.detokenize(seq))
    pm = pretty_midi.PrettyMIDI(io.BytesIO(data2))
    spb = 60.0/params.bpm
    print(f"\n{name}: n_instr={len(pm.instruments)} prompt_lead_notes={len(prompt)}")
    for i, inst in enumerate(pm.instruments):
        ps=[n.pitch for n in inst.notes]
        if not ps:
            print(f"  [{i}] prog={inst.program} drum={inst.is_drum} EMPTY"); continue
        cont=[n for n in inst.notes if n.start/spb >= 8-1e-6]
        cps=[n.pitch for n in cont]
        print(f"  [{i}] prog={inst.program} drum={inst.is_drum} n={len(ps)} range={min(ps)}-{max(ps)} "
              f"cont_n={len(cont)} cont_rng={(min(cps),max(cps)) if cps else None}")
