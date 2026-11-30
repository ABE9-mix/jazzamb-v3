# -*- coding: utf-8 -*-
"""端到端验证：发运动样本 → motion 特征 → 引擎参数。"""
import asyncio
import json
import math
import sys
import time

import websockets

sys.path.insert(0, r"F:\Audio\jazzamb-v3")


async def send_track(freq, amp, sec=3.0, hz=33):
    async with websockets.connect("ws://127.0.0.1:5401/ws", open_timeout=5) as ws:
        await ws.send(json.dumps({"type": "mode", "mode": "sensor"}))
        await asyncio.sleep(0.2)
        n = int(sec * hz)
        for i in range(n):
            t = i / hz
            await ws.send(json.dumps({
                "type": "motion_sample",
                "t": t,
                "x": amp * math.sin(2 * math.pi * freq * t),
                "y": amp * math.cos(2 * math.pi * freq * t) * 0.6,
            }))
            await asyncio.sleep(1.0 / hz)
        await asyncio.sleep(0.8)


def read_motion():
    with open(r"F:\Audio\jazzamb-v3\data\motifs\current.json", encoding="utf-8") as f:
        d = json.load(f)
    return d.get("motion") or {}


for label, freq, amp in (("slow 0.4Hz", 0.4, 0.8), ("fast 7Hz", 7.0, 0.15)):
    asyncio.run(send_track(freq, amp))
    time.sleep(0.4)
    m = read_motion()
    print(f"\n[{label}]")
    print(f"  samples={m.get('samples')} frequency={m.get('frequency')}Hz "
          f"vigor={m.get('vigor')} jerk={m.get('jerk')}")
    print(f"  subdivision={m.get('subdivision')} articulation={m.get('articulation')}")
    print(f"  params={m.get('params')}")

print("\n" + "=" * 70)
print("引擎侧读取")
print("=" * 70)
from jazzamb.engine.motif_bank import get_motion_features
mf = get_motion_features()
print(f"  get_motion_features() -> {mf}")

from jazzamb.mood.scenarios import scenario_to_params
from jazzamb.engine.rhythm import generate_rhythm_harmony
p = scenario_to_params("evening_dining", "us_swing")
p.bars_per_segment = 8
rh = generate_rhythm_harmony(p, 8)
drums = [e for e in rh if e.voice == "drums"]
print(f"  rhythm: 事件 {len(rh)} / 鼓 {len(drums)}  (受 motion.params.density 调节)")
