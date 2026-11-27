# -*- coding: utf-8 -*-
"""双 Deck 音频引擎。

核心约束：
- 两个 Deck 都保存已经渲染好的 numpy 立体声缓冲；
- 声卡回调只做“按采样位置取样 + 等功率 crossfade”，不生成、不读盘；
- 切换从当前 Deck 对齐到目标 Deck 的小节线开始，目标 Deck 的第一个采样
  （即它自己的第 1 小节强拍）正好落在目标小节线上；
- 音频回调按采样级切块，即使目标点落在回调块内部也不会被量化到块边界。

离线验证时可直接反复调用 process_block()，不需要声卡。
"""
from __future__ import annotations

import math
import threading
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import numpy as np

from .clock import MusicalClock


def _as_stereo(audio: np.ndarray, channels: int = 2) -> np.ndarray:
    """统一为 float32 [N, channels]；单声道复制，多声道取前 channels 路。"""
    arr = np.asarray(audio, dtype=np.float32)
    if arr.ndim == 1:
        arr = np.stack([arr] * channels, axis=1)
    elif arr.ndim == 2:
        if arr.shape[1] == 1:
            arr = np.repeat(arr, channels, axis=1)
        elif arr.shape[1] < channels:
            pad = np.zeros((arr.shape[0], channels - arr.shape[1]), dtype=np.float32)
            arr = np.concatenate([arr, pad], axis=1)
        elif arr.shape[1] > channels:
            arr = arr[:, :channels]
    else:
        raise ValueError(f"音频必须是 1D 或 2D，收到 shape={arr.shape}")
    return np.ascontiguousarray(arr, dtype=np.float32)


@dataclass
class Deck:
    """一个已经渲染好的音频 Deck。pos 以采样为单位。"""

    name: str
    sample_rate: int = 44100
    audio: Optional[np.ndarray] = None
    bpm: float = 112.0
    bars: int = 0
    pos: int = 0
    gain: float = 1.0
    meta: Dict = field(default_factory=dict)
    nominal_duration: float = 0.0   # 不含尾音的名义时长；0=用全长（兼容旧调用）

    @property
    def loaded(self) -> bool:
        return self.audio is not None and len(self.audio) > 0

    @property
    def duration(self) -> float:
        return (len(self.audio) / float(self.sample_rate)) if self.loaded else 0.0

    @property
    def nominal_sec(self) -> float:
        """名义时长（不含 1.8s 尾音）；未设置时等于全长。"""
        return self.nominal_duration if self.nominal_duration > 0 else self.duration

    @property
    def nominal_remaining(self) -> int:
        """距名义结束还有多少采样（切换应以它为准，而不是含尾音的总长）。"""
        n = int(round(self.nominal_sec * self.sample_rate))
        return max(0, n - self.pos)

    @property
    def samples_per_bar(self) -> float:
        return self.sample_rate * 4.0 * 60.0 / float(self.bpm)

    @property
    def remaining(self) -> int:
        return max(0, len(self.audio) - self.pos) if self.loaded else 0

    def load(self, audio: np.ndarray, bpm: float, bars: int, sample_rate: int,
             meta: Optional[Dict] = None, nominal_sec: Optional[float] = None) -> None:
        self.audio = _as_stereo(audio)
        self.sample_rate = int(sample_rate)
        self.bpm = float(bpm)
        self.bars = int(bars)
        self.pos = 0
        self.gain = 1.0
        self.meta = dict(meta or {})
        self.nominal_duration = float(nominal_sec) if nominal_sec else 0.0

    def unload(self) -> None:
        self.audio = None
        self.pos = 0
        self.gain = 0.0
        self.meta = {}

    def reset(self) -> None:
        self.pos = 0
        self.gain = 1.0

    def read(self, frames: int, channels: int = 2) -> np.ndarray:
        """读取 frames 个采样，越界补零；同时推进 pos。"""
        out = np.zeros((frames, channels), dtype=np.float32)
        if self.loaded:
            remaining = len(self.audio) - self.pos
            take = min(frames, max(0, remaining))
            if take > 0:
                out[:take] = self.audio[self.pos:self.pos + take]
        self.pos += frames
        return out


class DeckEngine:
    """双 Deck 混音引擎（实时回调 / 离线块处理共用一套逻辑）。"""

    def __init__(self, samplerate: int = 44100, channels: int = 2,
                 bpm: float = 112.0, beats_per_bar: int = 4,
                 crossfade_sec: float = 0.8, block_size: int = 512,
                 auto_switch: bool = True, **kwargs):
        # 兼容 sample_rate= / sr= / fade_sec= / segment_bars= 的调用习惯
        if "sample_rate" in kwargs:
            samplerate = int(kwargs.pop("sample_rate"))
        if "sr" in kwargs:
            samplerate = int(kwargs.pop("sr"))
        if "fade_sec" in kwargs:
            crossfade_sec = float(kwargs.pop("fade_sec"))
        segment_bars = int(kwargs.pop("segment_bars", 8))
        release_played_deck = bool(kwargs.pop("release_played_deck", False))
        if kwargs:
            raise TypeError(f"未知参数: {', '.join(sorted(kwargs))}")
        if channels != 2:
            raise ValueError("当前输出引擎固定为立体声（channels=2）")
        self.sr = int(samplerate)
        self.channels = int(channels)
        self.bpm = float(bpm)
        self.beats_per_bar = int(beats_per_bar)
        self.crossfade_sec = max(0.01, float(crossfade_sec))
        self.segment_bars = int(segment_bars)
        self.block_size = int(block_size)
        self.auto_switch = bool(auto_switch)
        self.release_played_deck = bool(release_played_deck)
        # 单调时钟负责对外的时间轴；音频回调内部仍以采样位置为准，
        # 两者分离能保证不被 Python 线程调度抖动影响小节对齐。
        self.clock = MusicalClock(self.bpm, self.beats_per_bar)

        self.decks: Dict[str, Deck] = {
            "A": Deck("A", sample_rate=self.sr, bpm=self.bpm),
            "B": Deck("B", sample_rate=self.sr, bpm=self.bpm),
        }
        self.active = "A"
        self._global_sample = 0
        self._active_start_sample = 0
        self._fade_from: Optional[Deck] = None
        self._fade_to: Optional[Deck] = None
        self._fade_pos = 0
        self._fade_total = max(1, int(round(self.crossfade_sec * self.sr)))
        self._fade_start_sample = 0
        self._pending_target_sample: Optional[int] = None
        self._pending_to: Optional[str] = None
        self._pending_bar_index: Optional[int] = None
        self._lock = threading.RLock()
        self._stream = None
        self._sink = None
        self._running = False
        self.switch_log: List[Dict] = []
        self._last_callback_error: Optional[BaseException] = None

    # ---------------------------------------------------------------- 装载
    def load_deck(self, name: str, audio: np.ndarray, bpm: Optional[float] = None,
                  bars: Optional[int] = None, meta: Optional[Dict] = None,
                  nominal_sec: Optional[float] = None) -> None:
        if name not in self.decks:
            raise ValueError("Deck 名称只能是 A 或 B")
        audio_arr = _as_stereo(audio, self.channels)
        deck = self.decks[name]
        if bars is None:
            bpm_use = float(bpm or deck.bpm or self.bpm)
            bars = max(1, int(round(len(audio_arr) / (self.sr * (60.0 / bpm_use) * self.beats_per_bar))))
        deck.load(audio_arr, float(bpm or deck.bpm or self.bpm), bars, self.sr, meta,
                  nominal_sec=nominal_sec)
        if name == self.active and self._global_sample == self._active_start_sample:
            deck.pos = 0

    def unload_deck(self, name: str) -> None:
        self.decks[name].unload()

    # 兼容调用方常见的简写
    load = load_deck
    unload = unload_deck

    def start_playback(self, name: str = "A", at_sample: Optional[int] = None) -> None:
        """指定当前 Deck；at_sample 用于离线测试对齐全局采样轴。"""
        with self._lock:
            if not self.decks[name].loaded:
                raise RuntimeError(f"Deck {name} 尚未装载音频")
            self.active = name
            self._active_start_sample = int(self._global_sample if at_sample is None else at_sample)
            if at_sample is not None:
                self._global_sample = int(at_sample)
            self.decks[name].reset()
            self.clock.start()
            self._pending_target_sample = None
            self._pending_to = None
            self._pending_bar_index = None

    # ---------------------------------------------------------------- 调度切换
    def _bar_float_samples(self, bpm: float) -> float:
        return self.sr * self.beats_per_bar * 60.0 / float(bpm)

    def request_switch_at_bar(self, bar_index: int) -> Dict:
        """从当前 Deck 的起点算起，在第 bar_index 个小节线（0-based）切换。

        bar_index=1 表示当前 Deck 的第 2 小节线。返回计划采样位置，
        实际执行点由音频回调精确切块到该采样。
        """
        with self._lock:
            if self._fade_from is not None:
                return {"ok": False, "reason": "正在 crossfade"}
            current = self.decks[self.active]
            target_name = "B" if self.active == "A" else "A"
            target = self.decks[target_name]
            if not current.loaded or not target.loaded:
                return {"ok": False, "reason": "Deck 未就绪"}
            bar_index = int(bar_index)
            if bar_index < 0:
                return {"ok": False, "reason": "bar_index 必须 >= 0"}
            bar_samples = self._bar_float_samples(current.bpm)
            target_sample = int(self._active_start_sample + round(bar_index * bar_samples))
            if target_sample <= self._global_sample:
                return {"ok": False, "reason": "目标小节已经过去", "target_sample": target_sample}
            self._pending_target_sample = target_sample
            self._pending_to = target_name
            self._pending_bar_index = bar_index
            return {
                "ok": True,
                "from": self.active,
                "to": target_name,
                "bar_index": bar_index,
                "target_sample": target_sample,
                "target_sec": target_sample / self.sr,
                "lead_sec": (target_sample - self._global_sample) / self.sr,
                "bar_seconds": bar_samples / self.sr,
            }

    def request_switch_next_bar(self, min_lead_sec: float = 0.02) -> Dict:
        """在“下一个严格未来的小节线”切换。"""
        with self._lock:
            current = self.decks[self.active]
            if not current.loaded:
                return {"ok": False, "reason": "当前 Deck 未就绪"}
            bar_samples = self._bar_float_samples(current.bpm)
            rel = self._global_sample - self._active_start_sample
            next_index = int(math.floor(rel / bar_samples)) + 1
            target_sample = int(self._active_start_sample + round(next_index * bar_samples))
            if target_sample - self._global_sample < int(min_lead_sec * self.sr):
                next_index += 1
                target_sample = int(self._active_start_sample + round(next_index * bar_samples))
            return self.request_switch_at_bar(next_index)

    # 兼容旧命名
    force_next_bar = request_switch_next_bar

    def cancel_pending_switch(self) -> bool:
        with self._lock:
            had = self._pending_target_sample is not None
            self._pending_target_sample = None
            self._pending_to = None
            self._pending_bar_index = None
            return had

    # ---------------------------------------------------------------- 混音
    def _mix_chunk(self, frames: int) -> np.ndarray:
        """混合一个短块；调用方保证不会跨越切换点/淡入淡出端点。"""
        out = np.zeros((frames, self.channels), dtype=np.float32)
        if self._fade_from is not None and self._fade_to is not None:
            p0 = self._fade_pos
            p = (p0 + np.arange(frames, dtype=np.float32)) / float(self._fade_total)
            p = np.clip(p, 0.0, 1.0)
            # 等功率曲线：g_from^2 + g_to^2 = 1，避免中间凹陷或过冲
            g_to = np.sin(p * math.pi / 2.0)
            g_from = np.cos(p * math.pi / 2.0)
            out += self._fade_from.read(frames, self.channels) * g_from[:, None]
            out += self._fade_to.read(frames, self.channels) * g_to[:, None]
            self._fade_pos += frames
        else:
            active = self.decks[self.active]
            if active.loaded:
                out += active.read(frames, self.channels)
        return out

    def _begin_fade(self, target_sample: int) -> None:
        if self._pending_to is None:
            return
        target = self.decks[self._pending_to]
        if not target.loaded:
            self._pending_target_sample = None
            self._pending_to = None
            return
        current = self.decks[self.active]
        target.pos = 0
        target.gain = 0.0
        current.gain = 1.0
        self._fade_from = current
        self._fade_to = target
        self._fade_pos = 0
        self._fade_total = max(1, int(round(self.crossfade_sec * self.sr)))
        self._fade_start_sample = int(target_sample)
        self.switch_log.append({
            "from": current.name,
            "to": target.name,
            "bar_index": self._pending_bar_index,
            "from_start_sample": self._active_start_sample,
            "scheduled_sample": int(self._pending_target_sample) if self._pending_target_sample is not None else int(target_sample),
            "actual_sample": int(target_sample),
            "actual_sec": target_sample / self.sr,
            "crossfade_sec": self.crossfade_sec,
        })
        self._pending_target_sample = None
        self._pending_to = None
        self._pending_bar_index = None

    def _finish_fade(self) -> None:
        if self._fade_from is None or self._fade_to is None:
            return
        old = self._fade_from
        new = self._fade_to
        new.gain = 1.0
        old.gain = 0.0
        if getattr(self, "release_played_deck", False):
            old.unload()          # 释放已播完的旧 Deck，让上层预取补入新片段
        else:
            old.pos = 0
        self.active = new.name
        self._active_start_sample = self._fade_start_sample
        self._fade_from = None
        self._fade_to = None
        self._fade_pos = 0
        if self.switch_log:
            self.switch_log[-1]["finish_sample"] = self._global_sample
            self.switch_log[-1]["finish_sec"] = self._global_sample / self.sr

    def _maybe_auto_schedule(self) -> None:
        if not self.auto_switch or self._fade_from is not None:
            return
        if self._pending_target_sample is not None:
            return
        active = self.decks[self.active]
        other_name = "B" if self.active == "A" else "A"
        other = self.decks[other_name]
        if not active.loaded or not other.loaded:
            return
        bar_samples = self._bar_float_samples(active.bpm)
        # 以「名义时长」为准：在 nominal 结束前 1 小节排队，于小节线切入下一 Deck；
        # 上一 Deck 多出的 1.8s 尾音参与 crossfade（不硬截断）。
        if active.nominal_remaining <= int(round(bar_samples * 1.0)):
            self.request_switch_next_bar(min_lead_sec=0.02)

    def process_block(self, frames: Optional[int] = None) -> np.ndarray:
        """处理并返回一个音频块；离线验证直接调用即可。"""
        nframes = int(frames or self.block_size)
        with self._lock:
            out = np.zeros((nframes, self.channels), dtype=np.float32)
            offset = 0
            guard = 0
            while offset < nframes:
                guard += 1
                if guard > 10000:
                    raise RuntimeError("process_block 内部循环异常")
                chunk = nframes - offset
                # 1) 若切换点落在本块内，先处理到切换点之前
                if self._fade_from is None and self._pending_target_sample is not None:
                    delta = self._pending_target_sample - self._global_sample
                    if delta <= 0:
                        self._begin_fade(self._pending_target_sample)
                        continue
                    chunk = min(chunk, delta)
                # 2) crossfade 期间不要越过淡出终点
                if self._fade_from is not None:
                    chunk = min(chunk, max(1, self._fade_total - self._fade_pos))
                if chunk <= 0:
                    continue
                out[offset:offset + chunk] = self._mix_chunk(chunk)
                self._global_sample += chunk
                offset += chunk
                if self._fade_from is not None and self._fade_pos >= self._fade_total:
                    self._finish_fade()
                self._maybe_auto_schedule()
            # 软限幅：对混音做统一的平滑饱和，不改变切换包络的连续性
            out = np.tanh(out * 1.05) * 0.95
            return np.ascontiguousarray(out, dtype=np.float32)

    # ---------------------------------------------------------------- 离线渲染
    def render_offline(self, seconds: float, block_size: Optional[int] = None) -> np.ndarray:
        """离线运行指定秒数，返回完整混音缓冲（用于测试/导出）。"""
        blocks = []
        total = int(round(float(seconds) * self.sr))
        done = 0
        step = int(block_size or self.block_size)
        while done < total:
            n = min(step, total - done)
            block = self.process_block(n)
            blocks.append(block)
            done += n
        if not blocks:
            return np.zeros((0, self.channels), dtype=np.float32)
        return np.concatenate(blocks, axis=0)

    # ---------------------------------------------------------------- 声卡
    def start(self, device=None, latency: str = "low", no_audio: bool = False):
        """打开声卡并开始回调；返回底层 AudioOutput。"""
        from jazzamb.output.audio import open_output
        with self._lock:
            if self._running:
                return self._sink
            self._running = True
            self.clock.start()
        try:
            self._sink = open_output(
                samplerate=self.sr,
                channels=self.channels,
                blocksize=self.block_size,
                dtype="float32",
                callback=self._callback,
                device=device,
                latency=latency,
                no_audio=no_audio,
                verbose=True,
            )
        except Exception:
            with self._lock:
                self._running = False
            raise
        return self._sink

    def stop(self) -> None:
        with self._lock:
            self._running = False
            sink = self._sink
            self._sink = None
        if sink is not None:
            sink.close()

    def _callback(self, outdata, frames, time_info, status) -> None:
        try:
            block = self.process_block(frames)
            outdata[:] = block
        except BaseException as exc:
            self._last_callback_error = exc
            outdata.fill(0.0)
            raise

    # ---------------------------------------------------------------- 状态
    def status(self) -> Dict:
        with self._lock:
            def info(deck: Deck) -> Dict:
                return {
                    "loaded": deck.loaded,
                    "pos_sec": round(deck.pos / self.sr, 4),
                    "duration": round(deck.duration, 4),
                    "nominal_sec": round(deck.nominal_sec, 4),
                    "bpm": deck.bpm,
                    "bars": deck.bars,
                    "gain": round(deck.gain, 4),
                }
            return {
                "active": self.active,
                "fading": self._fade_from is not None,
                "sample_cursor": self._global_sample,
                "time_sec": round(self._global_sample / self.sr, 4),
                "clock_beat": round(self.clock.beat_now(), 4),
                "block_size": self.block_size,
                "crossfade_sec": self.crossfade_sec,
                "A": info(self.decks["A"]),
                "B": info(self.decks["B"]),
                "switch_count": len(self.switch_log),
                "last_callback_error": repr(self._last_callback_error) if self._last_callback_error else None,
            }
