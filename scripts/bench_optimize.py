# -*- coding: utf-8 -*-
"""优化实测：int8 量化 / batch 采样 / 早停比例。"""
import sys
import time

sys.path.insert(0, r"F:\Audio\jazzamb-v3")

import numpy as np
import torch

from jazzamb.mood.scenarios import scenario_to_params
from jazzamb.engine.transformer_backend import TransformerBackend


def build_prompt(b, params, bars):
    from jazzamb.engine.rhythm import generate_rhythm_harmony
    from jazzamb.engine.lead import generate_lead
    ev = generate_rhythm_harmony(params, 2) + generate_lead(params, 2, seed=7)
    data = b._events_to_midi(ev, params.bpm)
    score = b.MIDI.midi2score(data)
    tk = np.asarray(b.tokenizer.tokenize(score))
    if tk.ndim == 1:
        tk = tk[None, :]
    return tk, max(24, int(bars) * 16)


p = scenario_to_params("evening_dining", "jp_club_jazz")
b = TransformerBackend.instance()
tk, max_events = build_prompt(b, p, 8)

print("=" * 74)
print("A. 基线（float32, batch=1）")
print("=" * 74)
t = time.time()
out = b.model.generate(prompt=tk, max_len=int(tk.shape[1]) + max_events,
                       temp=0.90, top_p=0.90, top_k=20)
t_base = time.time() - t
gen_tokens = int(out.shape[1]) - int(tk.shape[1]) if out.ndim == 2 else -1
print(f"  用时 {t_base:.2f}s  实际生成事件 {gen_tokens} / 预算 {max_events} "
      f"（占比 {gen_tokens/max_events:.0%}）")

print()
print("=" * 74)
print("B. int8 动态量化（Linear → qint8）")
print("=" * 74)
t = time.time()
mq = torch.quantization.quantize_dynamic(b.model, {torch.nn.Linear}, dtype=torch.qint8)
print(f"  量化 {time.time()-t:.1f}s（可缓存到磁盘复用）")
t = time.time()
out_q = mq.generate(prompt=tk, max_len=int(tk.shape[1]) + max_events,
                    temp=0.90, top_p=0.90, top_k=20)
t_q = time.time() - t
print(f"  用时 {t_q:.2f}s   →  加速 {t_base/max(t_q,1e-6):.2f}×")
q_gen = int(out_q.shape[1]) - int(tk.shape[1]) if out_q.ndim == 2 else -1
print(f"  生成事件 {q_gen}（与基线 {gen_tokens} 对比，差距应很小）")

print()
print("=" * 74)
print("C. batch=4（4 段并行采样，摊薄 prompt 与调度开销）")
print("=" * 74)
tk4 = np.repeat(tk[None, :, :], 4, axis=0)
t = time.time()
out4 = b.model.generate(prompt=tk4, batch_size=4, max_len=int(tk.shape[1]) + max_events,
                        temp=0.90, top_p=0.90, top_k=20)
t_b4 = time.time() - t
print(f"  4 段总用时 {t_b4:.2f}s  →  等效单段 {t_b4/4:.2f}s  "
      f"（相对单段 {t_base:.2f}s 加速 {t_base/(t_b4/4):.2f}×）")

print()
print("=" * 74)
print("汇总")
print("=" * 74)
print(f"  基线单段      : {t_base:6.2f}s")
print(f"  int8 单段     : {t_q:6.2f}s  ({t_base/max(t_q,1e-6):.2f}×)")
print(f"  float32 batch4: {t_b4/4:6.2f}s/段 ({t_base/(t_b4/4):.2f}×)")
