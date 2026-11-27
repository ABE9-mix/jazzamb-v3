# -*- coding: utf-8 -*-
"""调试 ArtisticPostProcessor 每步 max_leap / 覆盖。"""
import sys
sys.path.insert(0, r"F:\Audio\jazzamb-v3")

from jazzamb.contracts import MusicalParams
from jazzamb.mood.scenarios import scenario_to_params
from jazzamb.engine.transformer_backend import TransformerBackend
from jazzamb.engine.artistic import ArtisticPostProcessor

p = scenario_to_params("evening_dining", style="jp_club_jazz")
raw, info = TransformerBackend.instance().generate(p, bars=4)
print("raw n=", len(raw), "max_leap=", ArtisticPostProcessor.stats(raw, 4)["max_leap"])

pp = ArtisticPostProcessor(p, seed=1)
e = pp._range_fold(raw)
print("after fold  n=", len(e), "max_leap=", ArtisticPostProcessor.stats(e, 4)["max_leap"])
e = pp._leap_guard(e)
print("after leap  n=", len(e), "max_leap=", ArtisticPostProcessor.stats(e, 4)["max_leap"])
e = pp._merge_runs(e)
print("after merge n=", len(e), "max_leap=", ArtisticPostProcessor.stats(e, 4)["max_leap"])
e = pp._suppress_repeats(e)
print("after rep   n=", len(e), "max_leap=", ArtisticPostProcessor.stats(e, 4)["max_leap"])
e = pp._breath_tails(e, 4)
print("after breath n=", len(e), "max_leap=", ArtisticPostProcessor.stats(e, 4)["max_leap"], "rest=", ArtisticPostProcessor.stats(e, 4)["rest_ratio"])

# 打印所有 >12 的相邻对
ps = sorted(e, key=lambda x: x.beat)
for i in range(len(ps) - 1):
    d = abs(ps[i + 1].pitch - ps[i].pitch)
    if d > 12:
        print(f"  LEAP {d}: beat {ps[i].beat} p={ps[i].pitch} -> beat {ps[i+1].beat} p={ps[i+1].pitch}")
