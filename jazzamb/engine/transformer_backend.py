# -*- coding: utf-8 -*-
"""midi-model-tv2o-medium 真实推理后端（任务 2：Prompt + 采样 + 解码）。

模型：skytnt/midi-model-tv2o-medium（MIDIModel, Llama 12层/1024, vocab 3406, MIDITokenizerV2）
权重：models/midi-model-tv2o-medium/model.safetensors（446MB，本地已下载）

三层约束：
  1) 结构化审美 Prompt：2 小节和声稳定的引导乐句（rhythm + lead）先 token 化再接续
  2) 采样收敛：temp 0.82~0.98（随 energy/tension）、top_p=0.90、top_k=20、重复抑制 1.18（后处理层）
  3) 解码后交给 melody_polish.MelodyPolisher 做和弦咬合/轮廓/动机呼应/律动对齐
     （在后处理层 arrangement._polish_lead() 调用，本模块只负责采样与解码）
"""
from __future__ import annotations

import io
import os
import sys
import time
from typing import Dict, List, Optional, Tuple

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

# ---- generate_full 的音色 → 声部映射（GM program 号） ---------------------
# 钢琴/电钢（0 Acoustic Grand, 4 Electric Piano 1, 5 Electric Piano 2）→ comp
_COMP_PROGRAMS = frozenset({0, 4, 5})
# Pad 2~8（89 warm, 90 polysynth, 91 choir, 92 bowed, 93 metallic, 94 halo, 95 sweep）→ pad
_PAD_PROGRAMS = frozenset({89, 90, 91, 92, 93, 94, 95})
# Lead 类：66 Tenor Sax, 65 Alto Sax, 59 Muted Trumpet, 73 Flute, 56 Trumpet, 11 Vibraphone
_LEAD_PROGRAMS = frozenset({66, 65, 59, 73, 56, 11})
# Bass 32~39（Acoustic / Electric / Fretless / Slap / Synth Bass）
_BASS_PROGRAMS = frozenset(range(32, 40))

# 声部 → bus（NoteEvent.bus 契约：rhythm | harmony | lead）
_VOICE_BUS = {"drums": "rhythm", "bass": "rhythm",
              "comp": "harmony", "pad": "harmony", "lead": "lead"}

# ---- P2：设备选择（CPU / CUDA） ------------------------------------------
# JAZZAMB_TORCH_DEVICE = auto（默认）| cpu | cuda
#   auto : 有 CUDA 且显存余量 > 1 GiB 时用 cuda，否则 cpu
#   cpu  : 强制 CPU（A/B 对照，或 GPU 出问题后的一键回退路径）
#   cuda : 强制 CUDA（余量不足也尝试，OOM 时自动回落 CPU）
DEVICE_ENV = "JAZZAMB_TORCH_DEVICE"
#: 显存余量守卫：低于该值不上 GPU，避免和桌面/其他进程抢显存
VRAM_HEADROOM_BYTES = 1024 ** 3


def _fmt_gib(n: Optional[int]) -> str:
    return "?" if n is None else f"{n / (1024 ** 3):.2f} GiB"


def _env_device_mode() -> str:
    """读环境变量 JAZZAMB_TORCH_DEVICE；非法值按 auto 处理。"""
    v = (os.environ.get(DEVICE_ENV) or "auto").strip().lower()
    return v if v in ("auto", "cpu", "cuda") else "auto"


def _env_batch() -> int:
    """读 JAZZAMB_TORCH_BATCH（采样并发，默认 1 = 与 P2 之前完全一致）。"""
    try:
        return max(1, min(16, int(os.environ.get("JAZZAMB_TORCH_BATCH", "1"))))
    except Exception:
        return 1


def _cuda_free_bytes() -> Optional[int]:
    """当前 CUDA 设备剩余显存（字节）；不可用返回 None。"""
    import torch

    try:
        free, _total = torch.cuda.mem_get_info()
        return int(free)
    except Exception:
        return None


def _device(prefer: Optional[str] = None) -> Tuple[str, str]:
    """解析实际推理设备，返回 (device_str, 说明文字)。

    清单 P2 要求：`cuda` 仅当 CUDA 可用**且显存余量 > 1 GiB**；
    余量不足、无 CUDA、或强制 cpu 时返回 cpu（由上层走完全相同的代码路径）。
    """
    import torch

    mode = (prefer or _env_device_mode()).strip().lower()
    if mode not in ("auto", "cpu", "cuda"):
        mode = "auto"
    if mode == "cpu":
        return "cpu", f"强制 CPU（{DEVICE_ENV}=cpu）"
    if not torch.cuda.is_available():
        return "cpu", (f"无可用 CUDA（torch {torch.__version__}, "
                       f"cuda build {torch.version.cuda}）")
    try:
        name = torch.cuda.get_device_name(0)
    except Exception:
        name = "unknown"
    free = _cuda_free_bytes()
    if mode == "cuda":
        return "cuda", f"强制 CUDA：{name}（余量 {_fmt_gib(free)}）"
    if free is not None and free < VRAM_HEADROOM_BYTES:
        return "cpu", (f"显存余量不足 {VRAM_HEADROOM_BYTES / 1024 ** 3:.1f} GiB"
                       f"（实测 {_fmt_gib(free)} / {name}），自动回落 CPU")
    return "cuda", f"自动选择 CUDA：{name}（余量 {_fmt_gib(free)}）"


def _program_voice(program: int, is_drum: bool) -> Optional[str]:
    """按 GM 音色判断声部；不在映射表内的轨道返回 None（忽略）。"""
    if is_drum:
        return "drums"
    if program in _COMP_PROGRAMS:
        return "comp"
    if program in _PAD_PROGRAMS:
        return "pad"
    if program in _LEAD_PROGRAMS:
        return "lead"
    if program in _BASS_PROGRAMS:
        return "bass"
    return None


class TransformerBackend:
    """单例封装：模型只加载一次，后续 generate 复用。"""

    _inst = None

    @classmethod
    def instance(cls) -> "TransformerBackend":
        if cls._inst is None:
            cls._inst = cls()
        return cls._inst

    def __init__(self, model_dir: str = MODEL_DIR,
                 device: Optional[str] = None):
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
        del state                      # 权重已拷进模型，早释放 ~446 MB 系统内存
        self.model.eval()
        self.tokenizer = self.cfg.tokenizer
        self.load_info = dict(missing=len(missing), unexpected=len(unexpected),
                              vocab=self.tokenizer.vocab_size,
                              max_token_seq=self.tokenizer.max_token_seq)
        self.last_full_info: dict = {}
        # ---- P2：推理设备（auto / cpu / cuda；见 _device()）----
        self.device: str = "cpu"
        self.device_note: str = ""
        self.fallback_reason: Optional[str] = None   # 回落原因（验收用）
        # 采样并发：>1 只在 CUDA 上有意义（launch-bound，batch 提高吞吐不提高单流延迟）
        self.batch_size: int = _env_batch()
        self.to_device(device)

    # ------------------------------------------------------------------ #
    def to_device(self, mode: Optional[str] = None) -> str:
        """把模型搬到目标设备并更新 self.device；CUDA 失败就地回落 CPU。

        mode=None 时按环境变量 JAZZAMB_TORCH_DEVICE 判定（默认 auto）。
        返回实际生效的设备字符串（"cuda" / "cpu"）。
        """
        torch = self.torch
        dev, note = _device(mode)
        if dev == "cuda":
            try:
                self.model.to("cuda")
                torch.cuda.synchronize()
                torch.cuda.reset_peak_memory_stats()
                self.device, self.device_note = "cuda", note
                return self.device
            except Exception as e:   # 显存不足 / 驱动异常 → 就地回落
                self.fallback_reason = f"{type(e).__name__}: {e}"
                try:
                    torch.cuda.empty_cache()
                except Exception:
                    pass
                note = f"{note}（CUDA 迁移失败，已回落 CPU：{self.fallback_reason}）"
        try:
            self.model.to("cpu")
        except Exception:
            pass
        self.device, self.device_note = "cpu", note
        return self.device

    def device_summary(self) -> dict:
        """设备信息快照（基准/验收脚本打印用）。"""
        torch = self.torch
        info = dict(device=self.device, note=self.device_note,
                    torch=torch.__version__, cuda_build=torch.version.cuda,
                    cuda_available=bool(torch.cuda.is_available()),
                    fallback=self.fallback_reason, batch_size=self.batch_size)
        if info["cuda_available"]:
            try:
                info["gpu"] = torch.cuda.get_device_name(0)
                info["vram_peak"] = int(torch.cuda.max_memory_allocated())
                info["vram_reserved"] = int(torch.cuda.max_memory_reserved())
                info["vram_free"] = _cuda_free_bytes()
            except Exception as e:
                info["gpu_err"] = f"{type(e).__name__}: {e}"
        return info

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

    def _midi_to_voice_events(self, data: bytes, bpm: float) -> Dict[str, List[NoteEvent]]:
        """把整段生成 MIDI 按音轨音色拆成 voice 字典（generate_full 用）。

        模型原生长度可能超过请求小节数，这里不做裁剪（与 generate 行为一致，
        渲染 stem 时按小节时长截断）。拆分后某声部为空则保留空 list，
        由调用方（arrangement）走 RAG 兜底。
        """
        pm = pretty_midi.PrettyMIDI(io.BytesIO(data))
        spb = 60.0 / bpm
        voices: Dict[str, List[NoteEvent]] = {v: [] for v in _VOICE_BUS}
        for inst in pm.instruments:
            voice = _program_voice(int(inst.program), bool(inst.is_drum))
            if voice is None:
                continue
            bus = _VOICE_BUS[voice]
            for n in inst.notes:
                voices[voice].append(NoteEvent(
                    beat=round(n.start / spb, 4),
                    pitch=int(n.pitch),
                    duration=round(max(0.1, (n.end - n.start) / spb), 4),
                    velocity=int(max(1, min(127, n.velocity))),
                    bus=bus, voice=voice))
        for v in voices.values():
            v.sort(key=lambda x: x.beat)
        return voices

    # ------------------------------------------------------------------ #
    # ------------------------------------------------------------------ #
    def _seed_all(self, seed: int) -> None:
        """同时给 CPU / CUDA 全局 RNG 播种（仅 A/B 复现用）。"""
        torch = self.torch
        torch.manual_seed(seed)
        if torch.cuda.is_available():
            try:
                torch.cuda.manual_seed_all(seed)
            except Exception:
                pass

    def _generate_tokens(self, tokens, max_events: int, temp: float,
                         batch: Optional[int] = None):
        """跑一次 model.generate，CUDA OOM 时就地回落 CPU 重跑。

        返回 (out_numpy, fell_back)。采样参数（temp / top_p / top_k / max_len）
        与 P2 之前逐位一致；prompt 保持 numpy，由 midi_model.generate 内部
        `torch.from_numpy(prompt).to(device=self.device)` 搬到当前设备
        —— 模型已 .to(cuda)，self.device 即 cuda:0，输入张量随之前移。

        batch：并行采样条数（None → self.batch_size）。midi_model 的抽样循环
        是 **kernel launch 受限** 的（每事件 9 次 tiny forward），所以 batch
        几乎不增加墙钟：实测 18 小节 batch=1 9.5s / batch=4 11.9s / batch=8 12.5s
        —— 单流延迟靠 batch 救不了，但吞吐能线性放大。
        """
        torch = self.torch
        bs = max(1, int(self.batch_size if batch is None else batch))
        kwargs = dict(prompt=tokens, max_len=len(tokens) + max_events,
                      temp=temp, top_p=0.90, top_k=20, batch_size=bs)
        try:
            with torch.inference_mode():
                out = self.model.generate(**kwargs)
            if self.device == "cuda":
                # 同步后再返回：把 kernel 时间算进本次调用，而不是下一次
                torch.cuda.synchronize()
            return out, False
        except Exception as e:
            text = str(e).lower()
            oom = (type(e).__name__ == "OutOfMemoryError"
                   or "out of memory" in text or "cuda error" in text
                   or "cublas" in text)
            if not oom or self.device != "cuda":
                raise
            # 显存不足 → 释放缓存、整模型回落 CPU、同一 prompt 重跑一次
            self.fallback_reason = f"{type(e).__name__}: {e}"
            print(f"[transformer] CUDA 采样失败，回落 CPU 重跑：{self.fallback_reason}",
                  flush=True)
            try:
                torch.cuda.empty_cache()
            except Exception:
                pass
            self.to_device("cpu")
            with torch.inference_mode():
                return self.model.generate(**kwargs), True

    def _build_prompt(self, params: MusicalParams, prompt_bars: int = 2):
        """2 小节和声稳定引导乐句（结构化审美 Prompt）→ (tokens, events)。

        generate()/generate_full()/generate_full_batch() 共用同一份 prompt 构造，
        保证批量与单条采样的提示完全一致。
        """
        from jazzamb.engine.rhythm import generate_rhythm_harmony
        from jazzamb.engine.lead import generate_lead

        prompt_events = (generate_rhythm_harmony(params, prompt_bars)
                         + generate_lead(params, prompt_bars, seed=7))
        data = self._events_to_midi(prompt_events, params.bpm)
        score = self.MIDI.midi2score(data)
        tokens = np.asarray(self.tokenizer.tokenize(score))
        if tokens.ndim == 1:
            tokens = tokens[None, :]
        return tokens, prompt_events

    @staticmethod
    def _temp_for(params: MusicalParams,
                  temperature: Optional[float] = None) -> float:
        """随 energy/tension 收敛的采样温度（P2 之前的口径，未改）。"""
        energy = max(0.0, min(1.0, (float(params.density) - 0.20) / 0.60))
        temp = temperature if temperature is not None else round(
            0.82 + 0.16 * (0.60 * energy + 0.40 * float(params.tension)), 3)
        return max(0.82, min(0.98, temp))

    def _sample(self, params: MusicalParams, bars: int = 4,
                temperature: Optional[float] = None,
                seed: Optional[int] = None) -> Tuple[bytes, dict]:
        """执行一次完整采样并解码为 MIDI 字节，generate()/generate_full() 共用。

        seed 仅用于 A/B 复现（同时给 CPU/CUDA 全局 RNG 播种），默认 None 表示
        不干预随机状态——与 P2 之前的行为完全一致。
        """
        t0 = time.time()
        # ---- 1) 2 小节和声稳定引导乐句（结构化审美 Prompt）----
        prompt_bars = 2
        t_prompt = time.time()
        tokens, prompt_events = self._build_prompt(params, prompt_bars)
        prompt_ms = int((time.time() - t_prompt) * 1000)

        # ---- 2) 采样参数收敛 ----
        temp = self._temp_for(params, temperature)

        # ---- 3) 生成（原生 temp / top_p / top_k；设备由 self.device 决定）----
        max_events = max(24, int(bars) * 16)
        if seed is not None:
            self._seed_all(int(seed))
        t_model = time.time()
        out, fell_back = self._generate_tokens(tokens, max_events, temp)
        model_ms = int((time.time() - t_model) * 1000)
        seq = out[0] if out.ndim == 3 else out

        # ---- 4) 解码 ----
        t_dec = time.time()
        score2 = self.tokenizer.detokenize(seq)
        detok_ms = int((time.time() - t_dec) * 1000)
        t_midi = time.time()
        data2 = self.MIDI.score2midi(score2)
        midi_ms = int((time.time() - t_midi) * 1000)

        info = dict(
            gen_time_ms=int((time.time() - t0) * 1000),
            prompt_bars=prompt_bars, prompt_events=len(prompt_events),
            prompt_tokens=int(len(tokens)), max_events=max_events,
            temp=temp, top_p=0.90, top_k=20, repetition_penalty=1.18,
            device=self.device, batch_size=int(self.batch_size),
            fell_back_to_cpu=bool(fell_back),
            # 耗时分解（ms）：prompt 构造 / 模型采样 / token 反序列化 / 写 MIDI
            prompt_ms=prompt_ms, model_ms=model_ms,
            detok_ms=detok_ms, midi_ms=midi_ms,
        )
        return data2, info

    # ------------------------------------------------------------------ #
    def generate(self, params: MusicalParams, bars: int = 4,
                 temperature: Optional[float] = None,
                 seed: Optional[int] = None) -> Tuple[List[NoteEvent], dict]:
        data, info = self._sample(params, bars, temperature, seed)
        events = self._midi_to_events(data, params.bpm)
        info["raw_events"] = len(events)
        return events, info

    def generate_full(self, params: MusicalParams, bars: int = 4,
                      temperature: Optional[float] = None,
                      seed: Optional[int] = None) -> Dict[str, List[NoteEvent]]:
        """一次采样生成整段多轨 MIDI，并按音色拆分到 comp/pad/lead/bass/drums。

        与 generate() 使用同一套 prompt / 采样参数，只是保留全部音轨而不是
        只取主旋律轨。返回 dict 固定包含 5 个键；某声部为空时为空 list。
        """
        data, info = self._sample(params, bars, temperature, seed)
        voices = self._midi_to_voice_events(data, params.bpm)
        info["voice_counts"] = {k: len(v) for k, v in voices.items()}
        self.last_full_info = info
        return voices

    # ------------------------------------------------------------------ #
    def generate_full_batch(self, params: MusicalParams, bars_list,
                            temperature: Optional[float] = None,
                            seed: Optional[int] = None
                            ) -> Tuple[List[Dict[str, List[NoteEvent]]], dict]:
        """一次批量采样生成多段，返回 (voices 列表, info)。

        **为什么快**：midi_model.generate 的抽样循环每个事件要跑 9 次 tiny
        forward（1 次整段 + 8 次参数 token），耗时由 kernel launch 决定而非
        算力，因此 batch 几乎不增加墙钟（实测 18 小节 batch=1 9.5s /
        batch=4 11.9s / batch=8 12.5s）。一次生成 N 段 ≈ 生成 1 段的代价。

        各段小节数不同时统一按 `max(bars_list)` 采样（prompt、temp、top_p、
        top_k 与单条完全一致，各行独立抽样）；多出的内容由渲染层按小节时长
        截断——`_midi_to_voice_events` 的既有约定。
        """
        bars_list = [int(b) for b in bars_list]
        if not bars_list:
            return [], {}
        t0 = time.time()
        tokens, prompt_events = self._build_prompt(params)
        temp = self._temp_for(params, temperature)
        max_events = max(24, max(bars_list) * 16)
        n = len(bars_list)
        if seed is not None:
            self._seed_all(int(seed))
        t_model = time.time()
        out, fell_back = self._generate_tokens(tokens, max_events, temp, batch=n)
        model_ms = int((time.time() - t_model) * 1000)
        if out.ndim == 2:                      # 保险：单行结果补 batch 维
            out = out[None, ...]
        rows = []
        for row in out[:n]:
            score2 = self.tokenizer.detokenize(row)
            rows.append(self._midi_to_voice_events(
                self.MIDI.score2midi(score2), params.bpm))
        info = dict(gen_time_ms=int((time.time() - t0) * 1000), model_ms=model_ms,
                    bars_list=bars_list, max_events=max_events, temp=temp,
                    top_p=0.90, top_k=20, device=self.device, batch_size=n,
                    fell_back_to_cpu=bool(fell_back),
                    voice_counts=[{k: len(v) for k, v in r.items()} for r in rows])
        return rows, info
