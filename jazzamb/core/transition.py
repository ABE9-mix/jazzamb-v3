# -*- coding: utf-8 -*-
"""JazzAmbient v4.1 BPM 平滑斜坡（规范 2.3 B）。

设计原则：
1. 单次切换绝不一步跳到目标：每小节最多变化 ``max_step`` BPM；
2. 在满足步进上限的前提下做小节级线性斜坡（每小节变化量相等）；
3. ``bars`` 是斜坡的最短持续时间：若 ``abs(target-current)`` 过大，
   持续时间会自动延长到 ``ceil(delta / max_step)`` 个小节；
4. 节拍传输（transport）的绝对拍计数不在变速时归零，相位连续。

示例：60 → 140，max_step=8，bars=2
    实际需 10 个小节：60, 68, 76, 84, 92, 100, 108, 116, 124, 132, 140。
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, Optional


@dataclass(frozen=True)
class PhaseSnapshot:
    """BpmRamp 的只读相位快照。

    ``beat_count`` 是从斜坡起点累计的绝对拍数；读取本快照不会修改或
    清零该计数，因此可用来证明 BPM 变化期间 transport 相位连续。
    """

    bar_index: int
    bpm: float
    beat_count: float
    beat_phase: float       # 单拍内相位 [0, 1)
    bar_phase: float        # 小节内相位 [0, 1)
    continuous: bool = True

    def __bool__(self) -> bool:
        return self.continuous

    @property
    def phase(self) -> float:
        """小节内相位别名。"""
        return self.bar_phase

    def as_dict(self) -> Dict[str, object]:
        return {
            "bar_index": self.bar_index,
            "bpm": self.bpm,
            "beat_count": self.beat_count,
            "beat_phase": self.beat_phase,
            "bar_phase": self.bar_phase,
            "continuous": self.continuous,
        }


class BpmRamp:
    """按小节推进的线性 BPM 斜坡，保持节拍相位连续。"""

    def __init__(
        self,
        current: float,
        target: float,
        max_step: float = 8.0,
        bars: int = 2,
        *,
        beats_per_bar: float = 4.0,
    ) -> None:
        current = float(current)
        target = float(target)
        max_step = float(max_step)
        bars = int(bars)
        beats_per_bar = float(beats_per_bar)

        if current <= 0 or target <= 0:
            raise ValueError("current 和 target 必须大于 0")
        if max_step <= 0:
            raise ValueError("max_step 必须大于 0")
        if bars < 1:
            raise ValueError("bars 必须大于等于 1")
        if beats_per_bar <= 0:
            raise ValueError("beats_per_bar 必须大于 0")

        self.initial_bpm = current
        self.target_bpm = target
        self.max_step = max_step
        self.min_bars = bars
        self.beats_per_bar = beats_per_bar

        self._delta = target - current
        # 线性斜坡至少 bars 个小节；若一次跨度过大，则按 max_step 延长。
        step_limited_bars = int(math.ceil(abs(self._delta) / max_step - 1e-12))
        self.duration_bars = max(self.min_bars, step_limited_bars)
        self.step_size = self._delta / float(self.duration_bars)

        self._last_bar = 0
        self._last_bpm = current

    # ------------------------------------------------------------------ 查询
    def bpm_at(self, bar_index: int) -> float:
        """纯函数：返回第 ``bar_index`` 个小节线处的 BPM（不改变内部状态）。"""
        position = int(bar_index)
        if position < 0:
            raise ValueError("bar_index 不能为负数")
        position = min(position, self.duration_bars)
        if self.duration_bars <= 0:
            return self.target_bpm
        value = self.initial_bpm + self.step_size * position
        # 消除浮点尾差，确保终点精确等于 target。
        if abs(value - self.target_bpm) < 1e-9:
            value = self.target_bpm
        return round(value, 9)

    def step(self, bar_index: int) -> float:
        """推进并返回 ``bar_index`` 小节线处的 BPM。

        小节号必须单调不减；调用方每个小节线调用一次即可。
        """
        position = int(bar_index)
        if position < 0:
            raise ValueError("bar_index 不能为负数")
        if position < self._last_bar:
            raise ValueError("bar_index 不能回退（传输相位必须单调）")

        bpm = self.bpm_at(position)
        self._last_bar = position
        self._last_bpm = bpm
        return bpm

    def phase_continuous(
        self,
        bar_index: Optional[int] = None,
        beat_in_bar: float = 0.0,
    ) -> PhaseSnapshot:
        """返回相位快照；变速不重置累计拍数。

        Parameters
        ----------
        bar_index:
            查询的小节；缺省为最近一次 ``step`` 的小节。
        beat_in_bar:
            小节内拍偏移，0 ~ beats_per_bar。用于检查小节中途相位。
        """
        bar = self._last_bar if bar_index is None else int(bar_index)
        if bar < 0:
            raise ValueError("bar_index 不能为负数")
        beat = float(beat_in_bar)
        if beat < 0 or beat > self.beats_per_bar:
            raise ValueError("beat_in_bar 必须在 0 ~ beats_per_bar 之间")

        beat_count = float(bar) * self.beats_per_bar + beat
        return PhaseSnapshot(
            bar_index=bar,
            bpm=self.bpm_at(bar),
            beat_count=beat_count,
            beat_phase=beat_count % 1.0,
            bar_phase=(beat_count % self.beats_per_bar) / self.beats_per_bar,
        )

    # ------------------------------------------------------------------ 状态
    @property
    def current(self) -> float:
        """最近一次 step 返回的 BPM（只读别名）。"""
        return self._last_bpm

    @property
    def target(self) -> float:
        """目标 BPM。"""
        return self.target_bpm

    @property
    def bars(self) -> int:
        """构造函数传入的最短斜坡小节数。"""
        return self.min_bars

    @property
    def last_bar(self) -> int:
        return self._last_bar

    @property
    def current_bpm(self) -> float:
        return self._last_bpm

    @property
    def beat_count(self) -> float:
        """累计绝对拍数（只在 transport 起点为 0，变速不重置）。"""
        return float(self._last_bar) * self.beats_per_bar

    @property
    def at_target(self) -> bool:
        return abs(self._last_bpm - self.target_bpm) < 1e-9

    def remaining_bars(self, bar_index: Optional[int] = None) -> int:
        bar = self._last_bar if bar_index is None else int(bar_index)
        return max(0, self.duration_bars - bar)


__all__ = ["BpmRamp", "PhaseSnapshot"]
