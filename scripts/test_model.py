# -*- coding: utf-8 -*-
"""测试 midi-model-tv2o-medium 真实加载与生成。"""
import sys, time, os, traceback

SRC = r"F:\Audio\jazzamb-v3\tools\midi-model-src\midi-model-main"
sys.path.insert(0, SRC)

import torch
from safetensors.torch import load_file
from midi_model import MIDIModel, MIDIModelConfig

print("torch:", torch.__version__)
cfg = MIDIModelConfig.from_name("tv2o-medium")
print("config: vocab=", cfg.tokenizer.vocab_size, " max_token_seq=", cfg.tokenizer.max_token_seq)

t0 = time.time()
model = MIDIModel(cfg)
print(f"model init: {time.time()-t0:.1f}s")

t0 = time.time()
state = load_file(r"F:\Audio\jazzamb-v3\models\midi-model-tv2o-medium\model.safetensors")
missing, unexpected = model.load_state_dict(state, strict=False)
print(f"load state: {time.time()-t0:.1f}s  missing={len(missing)} unexpected={len(unexpected)}")
model.eval()

t0 = time.time()
try:
    out = model.generate(None, max_len=12, temp=0.9, top_p=0.9, top_k=20)
    print(f"generate OK: shape={out.shape}  time={time.time()-t0:.1f}s")
except Exception as e:
    print("generate FAIL:", type(e).__name__, e)
    traceback.print_exc()
