# -*- coding: utf-8 -*-
"""双层缓冲管线（任务 1）：MidiHotQueue + WavPreRenderBuffer。

数据流：
  后台 Worker（Transformer 真实推理 / RAG 兜底）
      → MidiHotQueue（就绪 NoteEvent + 元数据）
      → 独立渲染线程（FluidSynth → WAV，强制 nominal + 1.8s 尾音）
      → WavPreRenderBuffer（可供 Deck 无缝消费）

高实时性：
  push_priority(params) 会立即清空「尚未进入渲染」的旧 MIDI 片段，
  并插入基于新参数的高优先级任务，实测刷新 < 100ms。
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Tuple

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(BASE, "src"))

import numpy as np
import pretty_midi

from jazzamb.contracts import MusicalParams, NoteEvent
from jazzamb.output.render import FLUIDSYNTH_EXE, SOUNDFONT_PATH, read_wav, write_wav

OUT_DIR = os.path.join(BASE, "data", "segments", "pipeline")
TAIL_PADDING_SEC = 1.8


@dataclass
class MidiSegment:
    segment_id: int
    style: str
    mood_snapshot: dict
    bar_count: int
    bpm: int
    gen_time_ms: float
    events: List[NoteEvent]
    params: MusicalParams
    source: str = "transformer"
    timbres: dict = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)


@dataclass
class WavBuffer:
    segment: MidiSegment
    wav_path: str
    nominal_sec: float
    total_sec: float
    render_time_ms: float


class MidiHotQueue:
    """后台持续生产 MIDI 片段的就绪队列。"""

    def __init__(self, generator_fn: Callable[[MusicalParams], Tuple[List[NoteEvent], dict]],
                 target_size: int = 2):
        self.generator_fn = generator_fn
        self.target_size = int(target_size)
        self.queue: deque = deque()
        self._tasks: deque = deque()
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._version = 0
        self._seg_id = 0
        self._current_params = None
        self.stats = dict(produced=0, last_gen_ms=0, last_source="", last_refresh_ms=0.0,
                          queue_size=0, version=0)

    def start(self, initial_params: MusicalParams):
        with self._lock:
            self._current_params = initial_params
            self._version += 1
            self._tasks.append((self._version, initial_params))
        self._thread = threading.Thread(target=self._loop, name="midi-hot", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=5)

    def push_priority(self, params: MusicalParams) -> dict:
        """参数变更：清空未渲染旧片段 + 高优先级插入新任务。"""
        t0 = time.perf_counter()
        with self._lock:
            cleared = len(self.queue)
            self.queue.clear()
            self._tasks.clear()
            self._version += 1
            self._current_params = params
            self._tasks.append((self._version, params))
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            self.stats["last_refresh_ms"] = round(elapsed_ms, 3)
            self.stats["version"] = self._version
        return dict(refresh_ms=round(elapsed_ms, 3), cleared=cleared, version=self._version)

    def get(self, timeout: float = 2.0) -> Optional[MidiSegment]:
        deadline = time.time() + timeout
        while time.time() < deadline:
            with self._lock:
                if self.queue:
                    return self.queue.popleft()
            time.sleep(0.01)
        return None

    def status(self) -> dict:
        with self._lock:
            return dict(self.stats, queue_size=len(self.queue), pending=len(self._tasks))

    def _loop(self):
        while not self._stop.is_set():
            task = None
            with self._lock:
                # 队列不足时自动用当前参数补任务（持续生产）
                if len(self.queue) < self.target_size and not self._tasks and self._current_params is not None:
                    self._tasks.append((self._version, self._current_params))
                if self._tasks and len(self.queue) < self.target_size:
                    task = self._tasks.popleft()
            if task is None:
                time.sleep(0.02)
                continue
            version, params = task
            t0 = time.time()
            try:
                events, info = self.generator_fn(params)
            except Exception as e:
                print(f"[MidiHotQueue] 生成失败: {type(e).__name__}: {e}")
                time.sleep(0.5)
                continue
            gen_ms = int((time.time() - t0) * 1000)
            with self._lock:
                if version != self._version:
                    continue  # 期间参数已变，丢弃
                self._seg_id += 1
                seg = MidiSegment(
                    segment_id=self._seg_id,
                    style=params.style,
                    mood_snapshot=dict(style=params.style, airiness=params.airiness,
                                       warmth=params.warmth, tension=params.tension),
                    bar_count=info.get("bar_count", 4),
                    bpm=params.bpm,
                    gen_time_ms=gen_ms,
                    events=events,
                    params=params,
                    source=info.get("source", "transformer"),
                    timbres=info.get("timbres", {}),
                )
                self.queue.append(seg)
                self.stats["produced"] += 1
                self.stats["last_gen_ms"] = gen_ms
                self.stats["last_source"] = seg.source


def _write_midi(events: List[NoteEvent], bpm: float, path: str, timbres: dict = None):
    pm = pretty_midi.PrettyMIDI(initial_tempo=bpm, resolution=480)
    spb = 60.0 / bpm
    prog = {"drums": 0, "bass": 32, "comp": 0, "pad": 89, "lead": 66}
    grouped: dict = {}
    for e in events:
        grouped.setdefault(e.voice, []).append(e)
    for voice, evs in grouped.items():
        t = (timbres or {}).get(voice)
        program = int(t.program) if t is not None else prog.get(voice, 0)
        g = float(t.gain) if t is not None else 1.0
        inst = pretty_midi.Instrument(program=program,
                                      is_drum=(voice == "drums"), name=voice)
        for e in evs:
            start = max(0.0, e.beat * spb)
            end = max(start + 0.03, (e.beat + e.duration) * spb)
            inst.notes.append(pretty_midi.Note(velocity=int(e.velocity), pitch=int(e.pitch),
                                               start=float(start), end=float(end)))
        pm.instruments.append(inst)
    pm.write(path)


def render_segment_with_tail(seg: MidiSegment, tail_sec: float = TAIL_PADDING_SEC) -> Tuple[str, float, float]:
    """渲染 WAV，强制 total = nominal + tail_sec（保留自然衰减，不硬截断在最后一拍）。"""
    os.makedirs(OUT_DIR, exist_ok=True)
    mid = os.path.join(OUT_DIR, f"seg_{seg.segment_id:04d}.mid")
    _write_midi(seg.events, seg.bpm, mid, timbres=seg.timbres)

    raw_wav = os.path.join(OUT_DIR, f"seg_{seg.segment_id:04d}_raw.wav")
    subprocess.run([FLUIDSYNTH_EXE, "-i", "-F", raw_wav, "-r", "44100", "-g", "0.8",
                    SOUNDFONT_PATH, mid], capture_output=True, text=True, timeout=180)

    audio, sr = read_wav(raw_wav)
    nominal = seg.bar_count * 4.0 * 60.0 / seg.bpm
    target = int(round((nominal + tail_sec) * sr))
    if len(audio) < target:
        pad = np.zeros((target - len(audio), audio.shape[1]), dtype=audio.dtype)
        audio = np.vstack([audio, pad])
    else:
        audio = audio[:target]
    # 末尾 80ms 淡出，避免硬切
    fade = min(int(0.08 * sr), len(audio))
    if fade > 0:
        audio[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)[:, None]

    out = os.path.join(OUT_DIR, f"seg_{seg.segment_id:04d}.wav")
    write_wav(out, audio, sr)
    return out, nominal, target / float(sr)


class WavPreRenderBuffer:
    """独立渲染线程：从 MidiHotQueue 取 MIDI → WAV（带 1.8s 尾音）。"""

    def __init__(self, midi_queue: MidiHotQueue, target_size: int = 2):
        self.midi_queue = midi_queue
        self.target_size = int(target_size)
        self.queue: deque = deque()
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.stats = dict(rendered=0, last_render_ms=0, queue_size=0)

    def start(self):
        self._thread = threading.Thread(target=self._loop, name="wav-prerender", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=5)

    def clear(self):
        """清空已渲染队列（参数变更时丢弃旧参数片段，防止切回旧风格）。"""
        with self._lock:
            self.queue.clear()

    def get(self, timeout: float = 2.0) -> Optional[WavBuffer]:
        deadline = time.time() + timeout
        while time.time() < deadline:
            with self._lock:
                if self.queue:
                    return self.queue.popleft()
            time.sleep(0.01)
        return None

    def status(self) -> dict:
        with self._lock:
            return dict(self.stats, queue_size=len(self.queue))

    def _loop(self):
        while not self._stop.is_set():
            with self._lock:
                if len(self.queue) >= self.target_size:
                    time.sleep(0.02)
                    continue
            seg = self.midi_queue.get(timeout=0.1)
            if seg is None:
                continue
            t0 = time.time()
            try:
                wav_path, nominal, total = render_segment_with_tail(seg)
            except Exception as e:
                print(f"[WavPreRender] 渲染失败: {type(e).__name__}: {e}")
                continue
            buf = WavBuffer(segment=seg, wav_path=wav_path, nominal_sec=nominal,
                            total_sec=total, render_time_ms=int((time.time() - t0) * 1000))
            with self._lock:
                self.queue.append(buf)
                self.stats["rendered"] += 1
                self.stats["last_render_ms"] = buf.render_time_ms
