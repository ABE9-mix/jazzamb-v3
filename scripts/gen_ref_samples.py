# -*- coding: utf-8 -*-
"""用本地 Transformer 后端生成 6 段 **单声部 lead 旋律** 参考样本（jp 3 + us 3）。

为什么不用 backend.generate() 直接返回的 events：
  _midi_to_events() 取「音最多」的非鼓轨，实测抽到的是 comp 和弦轨（同拍多音叠加），
  不是旋律。这里复现与 generate() 完全相同的采样过程（同一 prompt / temp / top_p / top_k），
  再从 pretty_midi 的多轨输出里挑 program 66（Tenor Sax，即 prompt 里 lead 的音色）轨，
  并去掉前 2 小节 prompt 区，只保留模型续写的 8 小节旋律 —— 这才是真正的 lead ground truth。

输出（每段）：
  data/ref_samples/melody/<name>.json        单声部 lead events（beat 已 rebase 到 0）
  data/ref_samples/melody/<name>.mid         单声部 lead midi
  data/ref_samples/melody/<name>_tracks.json 全轨原始事件（诊断用）
"""
from __future__ import annotations

import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except Exception:
        pass

import io
import numpy as np
import pretty_midi

from jazzamb.contracts import MusicalParams, NoteEvent
from jazzamb.engine.transformer_backend import TransformerBackend, _VOICE_PROG

OUT_DIR = ROOT / "data" / "ref_samples" / "melody"
OUT_DIR.mkdir(parents=True, exist_ok=True)

PROMPT_BARS = 2
CONT_BARS = 8
LEAD_PROGRAMS = (65, 66, 67, 68, 71, 72)  # 各类萨克斯/主奏音色

JOBS = [
    ("jp_seed101", "jp_club_jazz", 101,
     MusicalParams(style="jp_club_jazz", bpm=112, swing=0.0, density=0.50,
                   airiness=0.55, warmth=0.60, tension=0.30)),
    ("jp_seed202", "jp_club_jazz", 202,
     MusicalParams(style="jp_club_jazz", bpm=116, swing=0.0, density=0.58,
                   airiness=0.45, warmth=0.62, tension=0.42)),
    ("jp_seed303", "jp_club_jazz", 303,
     MusicalParams(style="jp_club_jazz", bpm=110, swing=0.0, density=0.42,
                   airiness=0.62, warmth=0.58, tension=0.26)),
    ("us_seed404", "us_swing", 404,
     MusicalParams(style="us_swing", bpm=138, swing=0.66, density=0.55,
                   airiness=0.50, warmth=0.60, tension=0.30)),
    ("us_seed505", "us_swing", 505,
     MusicalParams(style="us_swing", bpm=142, swing=0.66, density=0.62,
                   airiness=0.42, warmth=0.62, tension=0.38)),
    ("us_seed606", "us_swing", 606,
     MusicalParams(style="us_swing", bpm=132, swing=0.66, density=0.48,
                   airiness=0.58, warmth=0.58, tension=0.24)),
]


def _json_default(o):
    try:
        return int(o)
    except Exception:
        return str(o)


def generate_full(params: MusicalParams, seed: int):
    """复现 TransformerBackend.generate 的采样，返回 pretty_midi 对象（多轨）。"""
    b = TransformerBackend.instance()
    from jazzamb.engine.rhythm import generate_rhythm_harmony
    from jazzamb.engine.lead import generate_lead

    prompt_events = (generate_rhythm_harmony(params, PROMPT_BARS)
                     + generate_lead(params, PROMPT_BARS, seed=7))
    data = b._events_to_midi(prompt_events, params.bpm)
    score = b.MIDI.midi2score(data)
    tokens = np.asarray(b.tokenizer.tokenize(score))
    if tokens.ndim == 1:
        tokens = tokens[None, :]

    energy = max(0.0, min(1.0, (float(params.density) - 0.20) / 0.60))
    temp = round(0.82 + 0.16 * (0.60 * energy + 0.40 * float(params.tension)), 3)
    temp = max(0.82, min(0.98, temp))
    max_events = max(24, CONT_BARS * 16)

    random.seed(seed)
    np.random.seed(seed % (2 ** 31 - 1))
    b.torch.manual_seed(seed)
    out = b.model.generate(prompt=tokens, max_len=len(tokens) + max_events,
                           temp=temp, top_p=0.90, top_k=20)
    seq = out[0] if out.ndim == 3 else out
    score2 = b.tokenizer.detokenize(seq)
    data2 = b.MIDI.score2midi(score2)
    pm = pretty_midi.PrettyMIDI(io.BytesIO(data2))
    return pm, dict(temp=temp, prompt_tokens=int(len(tokens)), max_events=max_events)


def track_events(inst, spb: float):
    evs = []
    for n in inst.notes:
        evs.append(NoteEvent(beat=round(n.start / spb, 4), pitch=int(n.pitch),
                             duration=round(max(0.1, (n.end - n.start) / spb), 4),
                             velocity=int(n.velocity), bus="lead", voice="lead"))
    evs.sort(key=lambda e: e.beat)
    return evs


def pick_lead_track(pm, spb):
    """从多轨里挑 lead 轨：优先 program 66/65 等萨克斯音色，其次最高音区非鼓轨。"""
    cands = []
    for inst in pm.instruments:
        if inst.is_drum or not inst.notes:
            continue
        pitches = [n.pitch for n in inst.notes]
        cands.append({
            "inst": inst,
            "program": inst.program,
            "n": len(inst.notes),
            "mean": sum(pitches) / len(pitches),
            "maxsim": max((sum(1 for m in inst.notes if abs(m.start - n.start) < 1e-4)
                           for n in inst.notes), default=1),
        })
    if not cands:
        return None, "none"
    # 1) 优先萨克斯/主奏音色里音最多的
    lead_like = [c for c in cands if c["program"] in LEAD_PROGRAMS]
    if lead_like:
        lead_like.sort(key=lambda c: (-c["n"], c["maxsim"]))
        return lead_like[0]["inst"], f"program={lead_like[0]['program']}"
    # 2) 兜底：最高平均音区的非鼓轨（旋律通常在顶层）
    cands.sort(key=lambda c: (-c["mean"], c["maxsim"]))
    return cands[0]["inst"], f"fallback highest mean={cands[0]['mean']:.1f}"


def main():
    b = TransformerBackend.instance()
    print(f"[load] {b.load_info}", flush=True)
    summary = []
    for name, style, seed, params in JOBS:
        print(f"[gen] {name} style={style} seed={seed} ...", flush=True)
        pm, info = generate_full(params, seed)
        spb = 60.0 / params.bpm
        prompt_beats = PROMPT_BARS * 4.0
        cont_end = prompt_beats + CONT_BARS * 4.0

        # 全轨诊断
        tracks = []
        for i, inst in enumerate(pm.instruments):
            evs = track_events(inst, spb)
            tracks.append({"idx": i, "program": inst.program, "is_drum": inst.is_drum,
                           "n": len(evs), "events": [
                               {"beat": e.beat, "pitch": e.pitch, "duration": e.duration,
                                "velocity": e.velocity} for e in evs]})
        (OUT_DIR / f"{name}_tracks.json").write_text(
            json.dumps({"name": name, "info": info, "tracks": tracks},
                       ensure_ascii=False, indent=2, default=_json_default), encoding="utf-8")

        inst, how = pick_lead_track(pm, spb)
        full = track_events(inst, spb)
        # 只保留 prompt 之后的续写，并 rebase 到 0
        cont = [NoteEvent(beat=round(e.beat - prompt_beats, 4), pitch=e.pitch,
                          duration=e.duration, velocity=e.velocity, bus="lead", voice="lead")
                for e in full if prompt_beats - 1e-6 <= e.beat < cont_end - 1e-6]
        # 若续写区为空，退回整轨（罕见）
        if not cont:
            cont = full

        data = {
            "name": name, "style": style, "seed": seed, "bpm": params.bpm,
            "bars": CONT_BARS, "lead_track": how,
            "params": {"style": params.style, "bpm": params.bpm, "swing": params.swing,
                       "density": params.density, "airiness": params.airiness,
                       "warmth": params.warmth, "tension": params.tension},
            "info": info,
            "events": [{"beat": e.beat, "pitch": e.pitch, "duration": e.duration,
                        "velocity": e.velocity, "voice": "lead"} for e in cont],
        }
        (OUT_DIR / f"{name}.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2, default=_json_default), encoding="utf-8")

        # 导出单声部 lead midi
        pm2 = pretty_midi.PrettyMIDI(initial_tempo=params.bpm, resolution=480)
        li = pretty_midi.Instrument(program=_VOICE_PROG["lead"], name="lead")
        for e in cont:
            s = max(0.0, e.beat * spb)
            en = max(s + 0.03, (e.beat + e.duration) * spb)
            li.notes.append(pretty_midi.Note(velocity=e.velocity, pitch=e.pitch, start=s, end=en))
        pm2.instruments.append(li)
        pm2.write(str(OUT_DIR / f"{name}.mid"))

        ps = [e.pitch for e in cont]
        summary.append((name, how, len(cont),
                        (min(ps), max(ps)) if ps else None,
                        round(max((e.beat for e in cont), default=0), 1)))
        print(f"[done] {name}: {how} n={len(cont)} range={summary[-1][3]} maxbeat={summary[-1][4]}",
              flush=True)
    print("SUMMARY:", summary, flush=True)


if __name__ == "__main__":
    main()
