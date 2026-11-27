# -*- coding: utf-8 -*-
"""单调时钟与前瞻调度。

设计目标：
1. 音乐时间轴只依赖 time.monotonic()，不受系统墙钟校时影响；
2. 所有“下一小节”“下一拍”的时间都从同一个锚点推导，避免累计漂移；
3. 前瞻调度器（lookahead）提前一小段时间派发工作量，音频回调里只做
   O(1) 的取样和混音，不生成、不读盘、不阻塞。
"""
from __future__ import annotations

import heapq
import itertools
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional


@dataclass(frozen=True)
class BarBoundary:
    """一个小节线在音乐时间轴和单调时钟上的位置。"""

    bar_index: int          # 从锚点开始计数的 0-based 小节号
    beat: float             # 绝对拍数
    time: float             # time.monotonic() 时间点


class MusicalClock:
    """把拍数映射到单调时间的轻量时钟。

    可随时改速度：改速时以“当前拍”为界重新锚定，已经走过的拍子不会倒退。
    """

    def __init__(self, bpm: float = 112.0, beats_per_bar: int = 4,
                 anchor_time: Optional[float] = None):
        if bpm <= 0:
            raise ValueError("bpm 必须大于 0")
        if beats_per_bar <= 0:
            raise ValueError("beats_per_bar 必须大于 0")
        self._bpm = float(bpm)
        self.beats_per_bar = int(beats_per_bar)
        self._anchor_time = float(anchor_time) if anchor_time is not None else None
        self._anchor_beat = 0.0
        self._lock = threading.RLock()

    # ---------------------------------------------------------------- 基本属性
    @property
    def bpm(self) -> float:
        with self._lock:
            return self._bpm

    @property
    def seconds_per_beat(self) -> float:
        with self._lock:
            return 60.0 / self._bpm

    @property
    def bar_seconds(self) -> float:
        with self._lock:
            return self.beats_per_bar * 60.0 / self._bpm

    @property
    def anchor_time(self) -> float:
        with self._lock:
            self._ensure_anchor()
            return self._anchor_time  # type: ignore[return-value]

    # ---------------------------------------------------------------- 时间换算
    def start(self, at: Optional[float] = None) -> float:
        """开始（或重置）音乐时间轴，返回锚点。"""
        with self._lock:
            self._anchor_time = time.monotonic() if at is None else float(at)
            self._anchor_beat = 0.0
            return self._anchor_time

    def _ensure_anchor(self) -> None:
        if self._anchor_time is None:
            self._anchor_time = time.monotonic()
            self._anchor_beat = 0.0

    def now(self) -> float:
        return time.monotonic()

    def elapsed(self, at: Optional[float] = None) -> float:
        with self._lock:
            self._ensure_anchor()
            t = time.monotonic() if at is None else float(at)
            return max(0.0, t - self._anchor_time)  # type: ignore[operator]

    def beat_at_time(self, at: Optional[float] = None) -> float:
        with self._lock:
            self._ensure_anchor()
            return self._anchor_beat + self.elapsed(at) / self.seconds_per_beat

    def beat_now(self) -> float:
        return self.beat_at_time(None)

    def time_at_beat(self, beat: float) -> float:
        with self._lock:
            self._ensure_anchor()
            return self._anchor_time + (float(beat) - self._anchor_beat) * self.seconds_per_beat  # type: ignore[operator]

    def set_bpm(self, bpm: float, at: Optional[float] = None) -> None:
        """在当前拍改速，保持音乐位置连续。"""
        if bpm <= 0:
            raise ValueError("bpm 必须大于 0")
        with self._lock:
            self._ensure_anchor()
            t = time.monotonic() if at is None else float(at)
            current_beat = self.beat_at_time(t)
            self._bpm = float(bpm)
            self._anchor_time = t
            self._anchor_beat = current_beat

    # ---------------------------------------------------------------- 小节线
    def bar_boundary(self, bar_index: int) -> BarBoundary:
        beat = float(bar_index) * self.beats_per_bar
        return BarBoundary(bar_index=int(bar_index), beat=beat, time=self.time_at_beat(beat))

    def next_bar_boundary(self, after: Optional[float] = None,
                          min_lead: float = 0.0) -> BarBoundary:
        """返回严格晚于 after 的下一小节线。

        after 缺省为当前单调时间；min_lead 用于确保目标至少还有这么多秒，
        防止调度命令刚好落在边界上造成“立刻切”的歧义。
        """
        with self._lock:
            now = time.monotonic() if after is None else float(after)
            current_beat = self.beat_at_time(now)
            bar_index = int(current_beat // self.beats_per_bar) + 1
            boundary = self.bar_boundary(bar_index)
            while boundary.time - now < float(min_lead):
                bar_index += 1
                boundary = self.bar_boundary(bar_index)
            return boundary


@dataclass(order=True)
class _ScheduledItem:
    due: float
    seq: int
    callback: Callable[..., Any]
    args: tuple
    kwargs: Dict[str, Any]
    cancelled: bool = False


class LookaheadScheduler:
    """单线程前瞻调度器。

    在 due - lookahead 时就把任务交给工作线程执行，适合提前生成/解码下一块
    音频；真正写入声卡的时刻仍由 DeckEngine 的采样位置决定。
    """

    def __init__(self, lookahead: float = 0.25, tick: float = 0.02):
        if lookahead <= 0 or tick <= 0:
            raise ValueError("lookahead 和 tick 必须大于 0")
        self.lookahead = float(lookahead)
        self.tick = float(tick)
        self._heap: list[_ScheduledItem] = []
        self._seq = itertools.count()
        self._lock = threading.RLock()
        self._wake = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._running = False
        self.errors: list[BaseException] = []

    def start(self) -> "LookaheadScheduler":
        with self._lock:
            if self._running:
                return self
            self._running = True
            self._thread = threading.Thread(target=self._loop, name="lookahead-scheduler", daemon=True)
            self._thread.start()
        return self

    def stop(self, timeout: float = 1.0) -> None:
        with self._lock:
            self._running = False
            self._wake.set()
            thread = self._thread
            self._thread = None
        if thread is not None:
            thread.join(timeout=timeout)

    def __enter__(self) -> "LookaheadScheduler":
        return self.start()

    def __exit__(self, exc_type, exc, tb) -> None:
        self.stop()

    def schedule_at(self, when: float, callback: Callable[..., Any],
                    *args: Any, **kwargs: Any) -> int:
        """按绝对 time.monotonic() 时间安排任务，返回任务号。"""
        item = _ScheduledItem(float(when), next(self._seq), callback, args, kwargs)
        with self._lock:
            heapq.heappush(self._heap, item)
            self._wake.set()
        return item.seq

    def schedule_after(self, delay: float, callback: Callable[..., Any],
                       *args: Any, **kwargs: Any) -> int:
        return self.schedule_at(time.monotonic() + max(0.0, float(delay)), callback, *args, **kwargs)

    def cancel(self, token: int) -> bool:
        with self._lock:
            for item in self._heap:
                if item.seq == token:
                    item.cancelled = True
                    return True
        return False

    def pending(self) -> int:
        with self._lock:
            return sum(1 for item in self._heap if not item.cancelled)

    def _loop(self) -> None:
        while True:
            with self._lock:
                if not self._running:
                    return
                now = time.monotonic()
                horizon = now + self.lookahead
                due_items: list[_ScheduledItem] = []
                while self._heap and self._heap[0].due <= horizon:
                    item = heapq.heappop(self._heap)
                    if not item.cancelled:
                        due_items.append(item)
                wait_for = self.tick
                if self._heap:
                    wait_for = min(wait_for, max(0.0, self._heap[0].due - now))
            for item in due_items:
                try:
                    item.callback(*item.args, **item.kwargs)
                except BaseException as exc:  # 调度线程不应因单个任务失败退出
                    self.errors.append(exc)
            with self._lock:
                if not self._running:
                    return
            self._wake.wait(timeout=wait_for)
            self._wake.clear()
