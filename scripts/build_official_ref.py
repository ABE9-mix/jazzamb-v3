# -*- coding: utf-8 -*-
"""从 _tracks.json 重建「官方 generate() 等价输出」= 非鼓轨里音最多那条（_midi_to_events 的选择），
截取 8 小节续写区并 rebase 到 0，写成 <name>.json + <name>.mid。

这样避免再次加载 446MB 模型，同时得到与 TransformerBackend.generate() 完全同口径的 lead 事件流。
"""
from __future__ import annotations
import json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path: sys.path.insert(0, str(ROOT))
for _s in (sys.stdout, sys.stderr):
    try: _s.reconfigure(encoding="utf-8")
    except Exception: pass
import pretty_midi
from jazzamb.engine.transformer_backend import _VOICE_PROG

REF = ROOT / "data" / "ref_samples" / "melody"
NAMES = ["jp_seed101","jp_seed202","jp_seed303","us_seed404","us_seed505","us_seed606"]
PROMPT, CONT = 8.0, 32.0

for name in NAMES:
    d = json.loads((REF/f"{name}_tracks.json").read_text(encoding="utf-8"))
    tracks = d["tracks"]
    # _midi_to_events 选择：非鼓轨中音符最多者
    non_drum = [t for t in tracks if not t["is_drum"] and t["n"] > 0]
    best = max(non_drum, key=lambda t: t["n"])
    cont = []
    for e in best["events"]:
        b = e["beat"]
        if PROMPT - 1e-6 <= b < PROMPT + CONT - 1e-6:
            cont.append({"beat": round(b - PROMPT, 4), "pitch": int(e["pitch"]),
                         "duration": round(float(e["duration"]), 4),
                         "velocity": int(e["velocity"]), "voice": "lead"})
    cont.sort(key=lambda x: (x["beat"], x["pitch"]))
    data = {
        "name": name, "style": d.get("style", ""), "seed": None, "bpm": None,
        "bars": 8, "source": f"official generate() equivalent = most-notes non-drum track (program={best['program']})",
        "params": {}, "info": d.get("info", {}),
        "events": cont,
    }
    # 保留 style/bpm：从原 job 参数补（_tracks.json 未存，用命名推断 + 默认）
    data["style"] = "jp_club_jazz" if name.startswith("jp") else "us_swing"
    data["bpm"] = 112 if name.startswith("jp") else 138
    (REF/f"{name}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    pm = pretty_midi.PrettyMIDI(initial_tempo=data["bpm"], resolution=480)
    spb = 60.0/data["bpm"]
    inst = pretty_midi.Instrument(program=_VOICE_PROG["lead"], name="lead")
    for e in cont:
        s = max(0.0, e["beat"]*spb); en = max(s+0.03, (e["beat"]+e["duration"])*spb)
        inst.notes.append(pretty_midi.Note(velocity=e["velocity"], pitch=e["pitch"], start=s, end=en))
    pm.instruments.append(inst)
    pm.write(str(REF/f"{name}.mid"))
    ps = [e["pitch"] for e in cont]
    print(f"{name}: program={best['program']} n={len(cont)} range={(min(ps),max(ps)) if ps else None} "
          f"maxbeat={max((e['beat'] for e in cont), default=0)}")
