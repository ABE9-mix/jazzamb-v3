# -*- coding: utf-8 -*-
"""midi-model-tv2o-medium 真实推理后端（任务 2：Prompt + 采样 + 解码）。

模型：skytnt/midi-model-tv2o-medium（MIDIModel, Llama 12层/1024, vocab 3406, MIDITokenizerV2）
权重：models/midi-model-tv2o-medium/model.safetensors（446MB，本地已下载）

三层约束：
  1) 结构化审美 Prompt：2 小节和声稳定的引导乐句（rhythm + lead）先 token 化再接续
  2) 采样收敛：temp 0.82~0.98（随 energy/tension）、top_p=0.90、top_k=20、重复抑制 1.18（后处理层）
  3) 解码后交给 ArtisticPostProcessor 做音域/大跳/连击/呼吸处理
"""
from __future__ import annotations

import io
import os
import sys
import time
from typing import List, Optional, Tuple

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SRC = os.path.join(BASE, "tools", "midi-model-src", "midi-model-main")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

import numpy as np
import pretty_midi

# 静默 midi_model 内部的 tqdm 进度条（避免验收日志被 100+ 行刷新淹没）
try:
    import tqdm as _tqdm_mod

    class _SilentTqdm:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def update(self, *a, **k):
            pass

    _tqdm_mod.tqdm = _SilentTqdm
except Exception:
    pass

from jazzamb.contracts import MusicalParams, NoteEvent

MODEL_DIR = os.path.join(BASE, "models", "midi-model-tv2o-medium")

_VOICE_CH = {"drums": 9, "bass": 1, "comp": 2, "pad": 3, "lead": 4}
_VOICE_PROG = {"drums": 0, "bass": 32, "comp": 0, "pad": 89, "lead": 66}


class TransformerBackend:
    """单例封装：模型只加载一次，后续 generate 复用。"""

    _inst = None

    @classmethod
    def instance(cls) -> "TransformerBackend":
        if cls._inst is None:
            cls._inst = cls()
        return cls._inst

    def __init__(self, model_dir: str = MODEL_DIR):
        import torch
        from safetensors.torch import load_file
        from midi_model import MIDIModel, MIDIModelConfig
        import MIDI as MIDIUtils

        self.torch = torch
        self.MIDI = MIDIUtils
        self.cfg = MIDIModelConfig.from_name("tv2o-medium")
        self.model = MIDIModel(self.cfg)
        state = load_file(os.path.join(model_dir, "model.safetensors"))
        missing, unexpected = self.model.load_state_dict(state, strict=False)
        self.model.eval()
        self.tokenizer = self.cfg.tokenizer
        self.load_info = dict(missing=len(missing), unexpected=len(unexpected),
                              vocab=self.tokenizer.vocab_size,
                              max_token_seq=self.tokenizer.max_token_seq)

    # ------------------------------------------------------------------ #
    def _events_to_midi(self, events: List[NoteEvent], bpm: float) -> bytes:
        pm = pretty_midi.PrettyMIDI(initial_tempo=bpm, resolution=480)
        spb = 60.0 / bpm
        grouped: dict = {}
        for e in events:
            v = e.voice if e.voice in _VOICE_CH else "lead"
            grouped.setdefault(v, []).append(e)
        for voice, evs in grouped.items():
            inst = pretty_midi.Instrument(program=_VOICE_PROG[voice],
                                          is_drum=(voice == "drums"), name=voice)
            for e in evs:
                start = max(0.0, e.beat * spb)
                end = max(start + 0.03, (e.beat + e.duration) * spb)
                inst.notes.append(pretty_midi.Note(velocity=int(e.velocity),
                                                   pitch=int(e.pitch),
                                                   start=float(start), end=float(end)))
            pm.instruments.append(inst)
        buf = io.BytesIO()
        pm.write(buf)
        return buf.getvalue()

    def _midi_to_events(self, data: bytes, bpm: float) -> List[NoteEvent]:
        pm = pretty_midi.PrettyMIDI(io.BytesIO(data))
        spb = 60.0 / bpm
        best = None
        for inst in pm.instruments:
            if inst.is_drum:
                continue
            if best is None or len(inst.notes) > len(best.notes):
                best = inst
        if best is None:
            return []
        out = []
        for n in best.notes:
            out.append(NoteEvent(beat=round(n.start / spb, 4), pitch=int(n.pitch),
                                 duration=round(max(0.1, (n.end - n.start) / spb), 4),
                                 velocity=int(n.velocity), bus="lead", voice="lead"))
        out.sort(key=lambda x: x.beat)
        return out

    # ------------------------------------------------------------------ #
    def generate(self, params: MusicalParams, bars: int = 4,
                 temperature: Optional[float] = None) -> Tuple[List[NoteEvent], dict]:
        t0 = time.time()
        from jazzamb.engine.rhythm import generate_rhythm_harmony
        from jazzamb.engine.lead import generate_lead

        # ---- 1) 2 小节和声稳定引导乐句（结构化审美 Prompt）----
        prompt_bars = 2
        prompt_events = (generate_rhythm_harmony(params, prompt_bars)
                         + generate_lead(params, prompt_bars, seed=7))
        data = self._events_to_midi(prompt_events, params.bpm)
        score = self.MIDI.midi2score(data)
        tokens = np.asarray(self.tokenizer.tokenize(score))
        if tokens.ndim == 1:
            tokens = tokens[None, :]

        # ---- 2) 采样参数收敛 ----
        energy = max(0.0, min(1.0, (float(params.density) - 0.20) / 0.60))
        temp = temperature if temperature is not None else round(
            0.82 + 0.16 * (0.60 * energy + 0.40 * float(params.tension)), 3)
        temp = max(0.82, min(0.98, temp))

        # ---- 3) 生成（原生 temp / top_p / top_k）----
        max_events = max(24, int(bars) * 16)
        out = self.model.generate(prompt=tokens, max_len=len(tokens) + max_events,
                                  temp=temp, top_p=0.90, top_k=20)
        seq = out[0] if out.ndim == 3 else out

        # ---- 4) 解码 ----
        score2 = self.tokenizer.detokenize(seq)
        data2 = self.MIDI.score2midi(score2)
        events = self._midi_to_events(data2, params.bpm)

        info = dict(
            gen_time_ms=int((time.time() - t0) * 1000),
            prompt_bars=prompt_bars, prompt_events=len(prompt_events),
            prompt_tokens=int(len(tokens)), max_events=max_events,
            temp=temp, top_p=0.90, top_k=20, repetition_penalty=1.18,
            raw_events=len(events),
        )
        return events, info
