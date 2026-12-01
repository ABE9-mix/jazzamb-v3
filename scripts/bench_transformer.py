# -*- coding: utf-8 -*-
"""性能基线：Transformer 采样耗时 vs bars；int8 动态量化对比。"""
import sys
import time

sys.path.insert(0, r"F:\Audio\jazzamb-v3")

from jazzamb.mood.scenarios import scenario_to_params
from jazzamb.engine.transformer_backend import TransformerBackend

p = scenario_to_params("evening_dining", "jp_club_jazz")

print("=" * 70)
print("加载模型（首段含加载）")
print("=" * 70)
t0 = time.time()
b = TransformerBackend.instance()
print(f"  加载 {time.time()-t0:.1f}s")

for bars in (8, 18):
    t = time.time()
    voices = b.generate_full(p, bars=bars)
    dt = time.time() - t
    counts = {k: len(v) for k, v in voices.items()}
    print(f"  bars={bars:<3} {dt:6.1f}s  voices={counts}")
print(f"  torch threads = {__import__('torch').get_num_threads()}")

print()
print("=" * 70)
print("int8 动态量化（Linear 层）速度对比")
print("=" * 70)
import torch
from safetensors.torch import load_file
from jazzamb.engine.transformer_backend import MODEL_DIR
import os

t = time.time()
model_q = torch.quantization.quantize_dynamic(
    b.model, {torch.nn.Linear}, dtype=torch.qint8)
print(f"  量化耗时 {time.time()-t:.1f}s")

# 用同一 prompt 走一次 generate
from jazzamb.engine.rhythm import generate_rhythm_harmony
from jazzamb.engine.lead import generate_lead
prompt_events = generate_rhythm_harmony(p, 2) + generate_lead(p, 2, seed=7)
data = b._events_to_midi(prompt_events, p.bpm)
midi = b._midi2score(data)
tokens = b.tokenizer.tokenize(midi)
import numpy as np
tokens = np.asarray(tokens)[None, :]

t = time.time()
with torch.no_grad():
    out = model_q.generate(prompt=torch.from_numpy(tokens).long(),
                           max_len=int(tokens.shape[1]) + 8 * 16,
                           temp=0.9, top_p=0.90, top_k=20)
dtq = time.time() - t
print(f"  int8 bars=8 {dtq:6.1f}s  out_tokens={tuple(out.shape)}")
