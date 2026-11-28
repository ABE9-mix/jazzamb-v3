# -*- coding: utf-8 -*-
"""从已保存的多轨输出里离线重建「最高声部旋律（skyline）」，检查其音乐性。

skyline：把所有非鼓轨的事件按 onset(0.125拍) 归并，取每个 onset 的最高音，
得到单声部旋律线（real transformer 输出的顶层旋律轮廓）。
仅取 prompt 之后的续写区（beat>=8），rebase 到 0。
"""
from __future__ import annotations
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
for _s in (sys.stdout, sys.stderr):
    try: _s.reconfigure(encoding="utf-8")
    except Exception: pass

REF = ROOT / "data" / "ref_samples" / "melody"
NAMES = ["jp_seed101", "jp_seed202", "jp_seed303", "us_seed404", "us_seed505", "us_seed606"]
PROMPT = 8.0


def skyline(tracks, prompt=PROMPT):
    onsets = {}
    for t in tracks:
        if t["is_drum"]:
            continue
        for e in t["events"]:
            if e["beat"] < prompt - 1e-6:
                continue
            key = round((e["beat"] - prompt) * 8) / 8.0
            if key not in onsets or e["pitch"] > onsets[key]["pitch"]:
                onsets[key] = {"beat": key, "pitch": e["pitch"],
                               "duration": e["duration"], "velocity": e["velocity"]}
    return [onsets[k] for k in sorted(onsets)]


def stats(evs, tag):
    if len(evs) < 2:
        print(f"  {tag}: n={len(evs)} (too few)")
        return
    ps = [e["pitch"] for e in evs]
    ivs = [ps[i + 1] - ps[i] for i in range(len(ps) - 1)]
    print(f"  {tag}: n={len(evs)} range={min(ps)}-{max(ps)} median={statistics.median(ps)} "
          f"mean|iv|={statistics.fmean(abs(x) for x in ivs):.1f} "
          f"step(=<2)={100*sum(1 for x in ivs if abs(x)<=2)/len(ivs):.0f}% "
          f"leap(>=5)={100*sum(1 for x in ivs if abs(x)>=5)/len(ivs):.0f}% "
          f"maxbeat={max(e['beat'] for e in evs):.1f}")


def main():
    for name in NAMES:
        p = REF / f"{name}_tracks.json"
        d = json.loads(p.read_text(encoding="utf-8"))
        evs = skyline(d["tracks"])
        print(name, "tracks:", [(t["program"], t["is_drum"], t["n"]) for t in d["tracks"]])
        stats(evs, "skyline")
        # 仅 comp(0)+lead(66) 的 skyline
        subset = [t for t in d["tracks"] if not t["is_drum"] and t["program"] in (0, 66, 65)]
        stats(skyline(subset), "skyline(comp+lead)")


if __name__ == "__main__":
    main()
