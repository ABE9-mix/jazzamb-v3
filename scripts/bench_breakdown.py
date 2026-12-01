# -*- coding: utf-8 -*-
"""分段耗时拆解：RAG 生成 / 旋律后处理 / 渲染 各占多少。"""
import sys
import time

sys.path.insert(0, r"F:\Audio\jazzamb-v3")

from jazzamb.mood.scenarios import scenario_to_params
from jazzamb.engine.rhythm import generate_rhythm_harmony
from jazzamb.engine.lead import generate_lead
from jazzamb.engine.melody_polish import MelodyPolisher
from jazzamb.engine.harmony import progression_for, comp_voicing_variant

p = scenario_to_params("evening_dining", "jp_club_jazz")
BARS = 18

def timeit(fn, n=5):
    ts = []
    for _ in range(n):
        t = time.time()
        r = fn()
        ts.append(time.time() - t)
    return sum(ts) / len(ts), r

print("=" * 74)
print(f"分段耗时（{BARS} 小节，取 5 次均值）")
print("=" * 74)

t_rh, rh = timeit(lambda: generate_rhythm_harmony(p, BARS, density_scale=0.6))
print(f"  generate_rhythm_harmony : {t_rh*1000:7.1f} ms  ({len(rh)} 事件)")

t_ld, ld = timeit(lambda: generate_lead(p, BARS, seed=7))
print(f"  generate_lead           : {t_ld*1000:7.1f} ms  ({len(ld)} 音符)")

t_mp, _ = timeit(lambda: MelodyPolisher(p, BARS, seed=7).process(ld))
print(f"  MelodyPolisher          : {t_mp*1000:7.1f} ms")

t_ch, _ = timeit(lambda: [comp_voicing_variant(c, b % 3) for b, c in enumerate(progression_for(p.style, BARS))])
print(f"  progression+voicing     : {t_ch*1000:7.1f} ms")

print()
print("=" * 74)
print("按当前 arrangement 结构估算一次整曲生成的时间构成")
print("=" * 74)
# 实测基线：transformer 1.25 s/bar（72 小节全部走一次 generate_full 的等价量）
TRANS_PER_BAR = 1.25
sections = [("intro", 7, ["pad", "comp"]),
            ("build", 16, ["lead", "pad", "comp", "bass", "drums"]),
            ("peak", 18, ["lead", "comp", "bass", "drums", "pad"]),
            ("breath", 9, ["pad", "comp"]),
            ("build2", 13, ["lead", "comp", "bass", "drums", "pad"]),
            ("outro", 9, ["lead", "pad", "comp", "bass"])]

tf_bars = 0
rag_calls = 0
for stage, bars, roles in sections:
    # comp/pad 全段走 transformer；lead 仅 peak/build2
    tf_bars += bars
    rag_calls += sum(1 for r in roles if r in ("drums", "bass"))
    if stage not in ("peak", "build2"):
        rag_calls += sum(1 for r in roles if r == "lead")
print(f"  Transformer 覆盖小节      : {tf_bars} / 72（每段一次 generate_full）")
print(f"  RAG 声部调用次数          : {rag_calls} 次 × generate_rhythm_harmony"
      f" ≈ {rag_calls*t_rh:.2f}s  ← 同段内重复计算")
print(f"  Transformer 估算          : {tf_bars*TRANS_PER_BAR:.1f}s（实测 1.25 s/bar）")
print(f"  RAG 估算                  : {rag_calls*t_rh:.2f}s")
print(f"  合计估算                  : {tf_bars*TRANS_PER_BAR + rag_calls*t_rh:.1f}s")
print()
print(f"  → Transformer 占比 {(tf_bars*TRANS_PER_BAR)/(tf_bars*TRANS_PER_BAR + rag_calls*t_rh):.0%}")
print(f"  → RAG 重复浪费（按每段 1 次计可省）: "
      f"{(rag_calls - len(sections))*t_rh:.2f}s / 次生成")
