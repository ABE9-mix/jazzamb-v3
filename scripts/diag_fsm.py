# -*- coding: utf-8 -*-
"""诊断：SongformFSM 连续 next_plan 是否正常 + MidiHotQueue 是否持续生产。"""
import sys, time
sys.path.insert(0, r"F:\Audio\jazzamb-v3")

from jazzamb.mood.scenarios import scenario_to_params
from jazzamb.engine.songform import SongformFSM

params = scenario_to_params("evening_dining", style="jp_club_jazz")
fsm = SongformFSM(params=params, seed=None, improv_probability=0.35)

print("=== FSM 连续 next_plan 30 次 ===")
total = 0
for i in range(30):
    try:
        plan = fsm.next_plan(params=params)
        total += plan.bars
        print(f"  {i+1:2d}: {plan.state.value:<18} role={plan.role.value:<14} bars={plan.bars:<2} style={plan.params.style} bar {plan.bar_start}-{plan.bar_end}")
    except StopIteration:
        print(f"  {i+1:2d}: STOPITERATION (fsm finished at bar {fsm.total_bars})")
        break
    except Exception as e:
        print(f"  {i+1:2d}: EXCEPTION {type(e).__name__}: {e}")
        break
print(f"总编排小节: {total}")
