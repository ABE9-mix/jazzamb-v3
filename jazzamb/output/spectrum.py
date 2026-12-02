# -*- coding: utf-8 -*-
"""实时频谱分析（给 UI 用）。

设计约束
--------
* **音频回调里绝对不能做 FFT**：回调跑在 PortAudio 的高优先级线程上，
  超过一个 block（1024 帧 ≈ 23ms）就会爆音。所以回调只做一次 memcpy。
* 分析放在独立线程，30Hz 跑一次 rfft(2048)，算 48 个对数频段。
* 结果做成「快起慢落」的包络：attack 0.55 / release 0.12，视觉上不抖。
* 同时保留最近 72 帧（约 2.4 秒）给瀑布图用。
"""
from __future__ import annotations

import threading
import time
from collections import deque
from typing import Deque, Dict, List, Optional

import numpy as np

SR_DEFAULT = 44100
FFT_SIZE = 2048
BANDS = 48
FPS = 30
HISTORY = 72
F_MIN = 40.0
F_MAX = 16000.0
DB_FLOOR = -72.0
DB_CEIL = 0.0
ATTACK = 0.55
RELEASE = 0.12
# 视觉动态范围：先按慢速 AGC 归一，再做 gamma 扩张（否则弱频段也被抬到 0.7，看起来像色块）
AGC_RELEASE = 0.995
AGC_FLOOR = 0.015
GAMMA = 1.7


class SpectrumTap:
    """音频块 → 频谱快照。

    用法：
        tap = SpectrumTap(samplerate=44100)
        tap.start()
        # 音频回调里（只做拷贝）：
        tap.push(block_mono)
        # UI 取数：
        tap.snapshot()   # {"bands":[48], "rms":0.1, "peak":0.2, "ts":...}
        tap.history()    # [[48], ...] 最近 72 帧
    """

    def __init__(self, samplerate: int = SR_DEFAULT, bands: int = BANDS,
                 fft_size: int = FFT_SIZE, fps: int = FPS):
        self.sr = int(samplerate)
        self.bands = int(bands)
        self.fft_size = int(fft_size)
        self.period = 1.0 / float(fps)

        self._buf = np.zeros(self.fft_size, dtype=np.float32)
        self._lock = threading.Lock()
        self._new_block = False

        self._window = np.hanning(self.fft_size).astype(np.float32)
        # 对数频段边界（Hz）→ FFT bin 索引
        edges = np.logspace(np.log10(F_MIN), np.log10(min(F_MAX, self.sr / 2 - 100)),
                            self.bands + 1)
        freqs = np.fft.rfftfreq(self.fft_size, d=1.0 / self.sr)
        self._bin_edges = np.searchsorted(freqs, edges)
        # 保证每个频段至少 1 个 bin
        for i in range(1, len(self._bin_edges)):
            if self._bin_edges[i] <= self._bin_edges[i - 1]:
                self._bin_edges[i] = self._bin_edges[i - 1] + 1
        self._bin_edges = np.clip(self._bin_edges, 0, len(freqs) - 1)

        self._values = np.zeros(self.bands, dtype=np.float32)
        self._history: Deque[np.ndarray] = deque(maxlen=HISTORY)
        self._rms = 0.0
        self._peak = 0.0
        self._ts = 0.0
        self._frames = 0
        self._running = False
        self._silence = False
        self._agc = 0.05
        self._thread: Optional[threading.Thread] = None

    # ---------------- 音频线程：只拷贝 ----------------
    def push(self, block: np.ndarray) -> None:
        """从音频回调调用。必须极快：一次 memcpy + 置标志。"""
        try:
            n = len(block)
            if n == 0:
                return
            if n >= self.fft_size:
                self._buf[:] = block[-self.fft_size:]
            else:
                self._buf[:-n] = self._buf[n:]
                self._buf[-n:] = block
            with self._lock:
                self._new_block = True
        except Exception:
            pass

    # ---------------- 分析线程 ----------------
    def _loop(self) -> None:
        while self._running:
            t0 = time.perf_counter()
            data = None
            with self._lock:
                if self._new_block:
                    data = self._buf.copy()
                    self._new_block = False
            if data is None and self._silence:
                data = np.zeros(self.fft_size, dtype=np.float32)
            if data is not None:
                self._analyse(data)
            dt = self.period - (time.perf_counter() - t0)
            if dt > 0:
                time.sleep(dt)

    def _analyse(self, data: np.ndarray) -> None:
        windowed = data * self._window
        spec = np.abs(np.fft.rfft(windowed)) / (self.fft_size * 0.5)
        db = 20.0 * np.log10(spec + 1e-9)
        norm = np.clip((db - DB_FLOOR) / (DB_CEIL - DB_FLOOR), 0.0, 1.0)

        out = np.zeros(self.bands, dtype=np.float32)
        for i in range(self.bands):
            a, b = int(self._bin_edges[i]), int(self._bin_edges[i + 1])
            if b <= a:
                b = a + 1
            seg = norm[a:b]
            out[i] = float(seg.max()) if len(seg) else 0.0

        # 逐帧 AGC：跟踪本帧最强频段，慢速回落，保证弱信号也有起伏
        frame_peak = float(np.max(out)) if out.size else 0.0
        self._agc = max(frame_peak, self._agc * AGC_RELEASE, AGC_FLOOR)
        if self._agc > 1e-6:
            out = np.clip(out / self._agc, 0.0, 1.0)
        out = np.power(out, GAMMA).astype(np.float32)

        # 快起慢落
        prev = self._values
        rising = out > prev
        self._values = np.where(rising,
                                prev + (out - prev) * ATTACK,
                                prev + (out - prev) * RELEASE).astype(np.float32)

        self._rms = float(np.sqrt(np.mean(np.square(data)) + 1e-12))
        self._peak = float(np.max(np.abs(data)))
        self._ts = time.time()
        if self._silence and float(np.max(self._values)) < 0.004:
            self._silence = False
        self._frames += 1
        self._history.append(self._values.copy())

    # ---------------- 生命周期 ----------------
    def silence(self) -> None:
        """让频谱自然衰减到基线（播放停止时调用）。"""
        self._silence = True

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._loop, name="spectrum-tap", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False

    # ---------------- 取数 ----------------
    def snapshot(self) -> Dict:
        return {
            "bands": [round(float(v), 4) for v in self._values],
            "rms": round(self._rms, 4),
            "peak": round(self._peak, 4),
            "ts": self._ts,
            "frames": self._frames,
            "bands_count": self.bands,
            "fps": FPS,
        }

    def history(self, n: int = HISTORY) -> List[List[float]]:
        items = list(self._history)[-int(n):]
        return [[round(float(v), 3) for v in row] for row in items]
