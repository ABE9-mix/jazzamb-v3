# -*- coding: utf-8 -*-
"""离线比较多种单声部抽取方案的旋律性，选最合理者作 ground truth。"""
from __future__ import annotations
import json, statistics, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path: sys.path.insert(0, str(ROOT))
for _s in (sys.stdout, sys.stderr):
    try: _s.reconfigure(encoding="utf-8")
    except Exception: pass

REF = ROOT / "data" / "ref_samples" / "melody"
NAMES = ["jp_seed101","jp_seed202","jp_seed303","us_seed404","us_seed505","us_seed606"]
PROMPT = 8.0

def top_voice(tracks, programs, prompt=PROMPT):
    onsets = {}
    for t in tracks:
        if t["is_drum"] or t["program"] not in programs:
            continue
        for e in t["events"]:
            if e["beat"] < prompt - 1e-6: continue
            key = round((e["beat"] - prompt) * 8) / 8.0
            if key not in onsets or e["pitch"] > onsets[key]["pitch"]:
                onsets[key] = {"beat": key, "pitch": e["pitch"], "duration": e["duration"], "velocity": e["velocity"]}
    return [onsets[k] for k in sorted(onsets)]

def report(evs):
    if len(evs) < 3: return None
    ps=[e["pitch"] for e in evs]; ivs=[ps[i+1]-ps[i] for i in range(len(ps)-1)]
    durs=[e["duration"] for e in evs]
    return dict(n=len(evs), rng=f"{min(ps)}-{max(ps)}", med=statistics.median(ps),
                miv=round(statistics.fmean(abs(x) for x in ivs),1),
                step=round(100*sum(1 for x in ivs if abs(x)<=2)/len(ivs)),
                leap=round(100*sum(1 for x in ivs if abs(x)>=5)/len(ivs)),
                uni=round(100*sum(1 for x in ivs if x==0)),
                dur=round(statistics.fmean(durs),2),
                maxb=round(max(e["beat"] for e in evs),1))

cands = {"lead66":{65,66}, "comp0_top":{0}, "pad89_top":{89}, "comp+lead":{0,65,66}}
agg = {k: [] for k in cands}
for name in NAMES:
    d = json.loads((REF/f"{name}_tracks.json").read_text(encoding="utf-8"))
    print(name)
    for k, progs in cands.items():
        evs = top_voice(d["tracks"], progs)
        r = report(evs)
        if r:
            agg[k].append(r)
            print(f"   {k:12s} {r}")
        else:
            print(f"   {k:12s} n={len(evs)} (sparse)")

print("\n==== 均值 ====")
for k, rs in agg.items():
    if not rs: continue
    print(f"{k:12s} n={statistics.fmean(r['n'] for r in rs):.1f} "
          f"miv={statistics.fmean(r['miv'] for r in rs):.1f} "
          f"step={statistics.fmean(r['step'] for r in rs):.0f}% "
          f"leap={statistics.fmean(r['leap'] for r in rs):.0f}% "
          f"uni={statistics.fmean(r['uni'] for r in rs):.0f}% "
          f"dur={statistics.fmean(r['dur'] for r in rs):.2f}")
