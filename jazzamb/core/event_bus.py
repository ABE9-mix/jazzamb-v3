# -*- coding: utf-8 -*-
"""JazzAmbient v4.1 统一事件总线（规范 2.3）。

职责：
1. 统一接收 ``ControlEvent``（也兼容字段同构的 ``AmbientEvent``）；
2. 按 priority（1 最高）排队，priority 相同时保持到达顺序；
3. 同 event_type 在去抖窗口（默认 300ms）内合并为一个事件，
   强度取最大值、优先级取更高者、其余字段采用最新事件；
4. 事件只在小节边界生效：``drain_due(bar_index)`` 返回所有
   ``effective_bar <= bar_index`` 的事件；``next_bar_events()``
   只取当前小节之后的下一小节，绝不跨边界预取。

线程模型：外部 Webhook / 定时器可能从不同线程 push，本模块内部使用
``RLock`` 保护队列与统计；所有方法可安全并发调用。时间统一使用
``time.monotonic``（可注入测试用 clock），不依赖系统墙钟。
"""
from __future__ import annotations

import heapq
import itertools
import threading
import time
from dataclasses import dataclass, replace
from typing import Callable, Dict, Iterable, List, Optional, Tuple

from jazzamb.contracts import ControlEvent


# 规范 2.3 A：所有合法事件类型
EVENT_TYPES: Tuple[str, ...] = (
    "trigger_improv",
    "rhythm_flourish",
    "spotlight",
    "style_change",
    "mood_update",
    "bpm_change",
    "preset_apply",
    "people_increased",
    "people_decreased",
    "window_opened",
    "window_closed",
    "custom",
)
_EVENT_TYPE_SET = frozenset(EVENT_TYPES)

PRIORITY_MIN = 1
PRIORITY_MAX = 9
DEFAULT_DEBOUNCE_MS = 300.0


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, float(value)))


@dataclass
class _QueueEntry:
    """队列中的一个待分发事件（含内部排序/去抖元数据）。"""

    event: ControlEvent
    effective_bar: int
    seq: int
    last_push_at: float
    entry_id: int
    generation: int = 0

    @property
    def priority(self) -> int:
        return self.event.priority


class EventBus:
    """统一事件总线。

    Parameters
    ----------
    debounce_ms:
        同 event_type 的合并窗口，默认 300ms。设为 0 可关闭去抖。
    default_delay_bars:
        push 未显式指定生效小节时，默认排到 ``当前小节 + delay``。
        默认 1，即“下一小节线”生效。
    clock:
        单调时钟函数，默认 ``time.monotonic``；测试可注入假时钟。
    """

    def __init__(
        self,
        debounce_ms: float = DEFAULT_DEBOUNCE_MS,
        *,
        default_delay_bars: int = 1,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        if debounce_ms < 0:
            raise ValueError("debounce_ms 不能为负数")
        if default_delay_bars < 0:
            raise ValueError("default_delay_bars 不能为负数")

        self.debounce_ms = float(debounce_ms)
        self.debounce_seconds = self.debounce_ms / 1000.0
        self.default_delay_bars = int(default_delay_bars)
        self._clock = clock or time.monotonic

        self._heap: List[Tuple[int, int, int, int]] = []
        self._entries: Dict[int, _QueueEntry] = {}
        self._latest_by_type: Dict[str, _QueueEntry] = {}
        self._seq = itertools.count()
        self._entry_id = itertools.count()
        self._lock = threading.RLock()
        self._current_bar = 0

        # 统计：received 为 API 收到的次数；enqueued 为通过校验进入队列的次数；
        # merged 为被去抖窗口合并掉的次数；dropped 为非法/过期/被清理的次数。
        self._received = 0
        self._enqueued = 0
        self._merged = 0
        self._dropped = 0
        self._dispatched = 0

    # ------------------------------------------------------------------ 入队
    def push(
        self,
        event: ControlEvent,
        bar_index: Optional[int] = None,
        *,
        bar: Optional[int] = None,
        now: Optional[float] = None,
    ) -> Optional[ControlEvent]:
        """接收一个事件。

        ``bar_index`` / ``bar`` 可显式指定生效小节；也可在 payload 中使用
        ``effective_bar`` / ``at_bar`` / ``bar_index`` / ``bar``。未指定时
        排在 ``当前小节 + default_delay_bars``，保证默认下一小节线生效。

        Returns
        -------
        ControlEvent | None
            实际入队（或参与合并后）的事件；非法/过期事件返回 None。
        """
        with self._lock:
            self._received += 1
            t = self._event_time(event, now)

            ev = self._coerce_event(event, t)
            if ev is None:
                self._dropped += 1
                return None

            effective_bar = self._resolve_effective_bar(ev, bar_index, bar)
            if effective_bar is None:
                self._dropped += 1
                return None

            self._enqueued += 1

            # ---- 300ms 去抖：同类型只保留最新，强度 max，优先级取更高 ----
            previous = self._latest_by_type.get(ev.event_type)
            if (
                previous is not None
                and previous.event.event_type == ev.event_type
                and self.debounce_seconds > 0.0
                and (t - previous.last_push_at) <= self.debounce_seconds
            ):
                merged = replace(
                    ev,
                    intensity=max(float(previous.event.intensity), float(ev.intensity)),
                    priority=min(int(previous.event.priority), int(ev.priority)),
                    ttl_bars=max(int(previous.event.ttl_bars), int(ev.ttl_bars)),
                )
                previous.event = merged
                previous.effective_bar = effective_bar
                previous.last_push_at = t
                previous.generation += 1
                self._merged += 1
                # 旧堆项通过 generation 失配惰性失效；新堆项保证优先级变化后顺序正确。
                heapq.heappush(
                    self._heap,
                    (merged.priority, previous.seq, previous.generation, previous.entry_id),
                )
                return merged

            entry = _QueueEntry(
                event=ev,
                effective_bar=effective_bar,
                seq=next(self._seq),
                last_push_at=t,
                entry_id=next(self._entry_id),
            )
            self._entries[entry.entry_id] = entry
            self._latest_by_type[ev.event_type] = entry
            heapq.heappush(self._heap, (ev.priority, entry.seq, 0, entry.entry_id))
            self._compact_heap()
            return ev

    def push_many(
        self,
        events: Iterable[ControlEvent],
        bar_index: Optional[int] = None,
        *,
        now: Optional[float] = None,
    ) -> List[ControlEvent]:
        """批量 push；返回实际入队/合并后的事件列表。"""
        accepted: List[ControlEvent] = []
        for event in events:
            stored = self.push(event, bar_index=bar_index, now=now)
            if stored is not None:
                accepted.append(stored)
        return accepted

    # ------------------------------------------------------------------ 分发
    def drain_due(
        self,
        bar_index: Optional[int] = None,
        *,
        bar: Optional[int] = None,
    ) -> List[ControlEvent]:
        """取出在 ``bar_index`` 小节线生效的全部事件（含此前积压）。

        返回顺序：priority 1 最先，同 priority 按首次到达顺序。
        同时把内部当前小节推进到 ``bar_index``。
        """
        target = self._resolve_bar_arg(bar_index, bar, "drain_due")
        with self._lock:
            self._current_bar = max(self._current_bar, target)
            return self._consume(lambda entry: entry.effective_bar <= target)

    def next_bar_events(
        self,
        bar_index: Optional[int] = None,
        *,
        bar: Optional[int] = None,
    ) -> List[ControlEvent]:
        """只分发“下一小节线”的事件，不跨边界。

        无参数时边界为内部当前小节 + 1。若调用方一直按小节推进，
        第二次调用才会看到原本排在再下一小节的事件。
        """
        with self._lock:
            target = (
                self._current_bar + 1
                if bar_index is None and bar is None
                else self._resolve_bar_arg(bar_index, bar, "next_bar_events")
            )
            self._current_bar = max(self._current_bar, target)
            return self._consume(lambda entry: entry.effective_bar <= target)

    def _consume(self, due) -> List[ControlEvent]:
        """内部消费逻辑；调用方必须持有锁。"""
        entries = [
            entry
            for entry in self._entries.values()
            if due(entry)
        ]
        entries.sort(key=lambda entry: (entry.event.priority, entry.seq))

        for entry in entries:
            self._entries.pop(entry.entry_id, None)
            if self._latest_by_type.get(entry.event.event_type) is entry:
                del self._latest_by_type[entry.event.event_type]

        self._dispatched += len(entries)
        self._compact_heap()
        return [entry.event for entry in entries]

    # ------------------------------------------------------------------ 状态
    @property
    def current_bar(self) -> int:
        with self._lock:
            return self._current_bar

    def set_current_bar(self, bar_index: int) -> None:
        """校准内部小节游标（例如从播放时钟同步）。"""
        value = int(bar_index)
        if value < 0:
            raise ValueError("bar_index 不能为负数")
        with self._lock:
            self._current_bar = value

    def pending(self) -> int:
        with self._lock:
            return len(self._entries)

    def clear(self) -> int:
        """清空待分发事件（停止/切曲时使用），返回被丢弃数量。"""
        with self._lock:
            count = len(self._entries)
            self._entries.clear()
            self._latest_by_type.clear()
            self._heap.clear()
            self._dropped += count
            return count

    def stats(self) -> Dict[str, object]:
        """入队 / 合并 / 丢弃等计数快照。"""
        with self._lock:
            return {
                "received": self._received,
                "enqueued": self._enqueued,
                "merged": self._merged,
                "dropped": self._dropped,
                "dispatched": self._dispatched,
                "pending": len(self._entries),
                "debounce_ms": self.debounce_ms,
            }

    def __len__(self) -> int:
        return self.pending()

    # ------------------------------------------------------------------ 内部工具
    def _event_time(self, event: ControlEvent, now: Optional[float]) -> float:
        """确定本次到达时间：显式 now 优先，其次事件 created_at，最后单调钟。"""
        if now is not None:
            return float(now)
        try:
            created_at = float(getattr(event, "created_at", 0.0) or 0.0)
        except (TypeError, ValueError):
            created_at = 0.0
        return created_at if created_at > 0.0 else self._clock()

    def _coerce_event(self, event: ControlEvent, now: float) -> Optional[ControlEvent]:
        """校验并复制事件，避免调用方后续修改影响队列。"""
        if event is None or not hasattr(event, "event_type"):
            return None
        event_type = str(getattr(event, "event_type", "")).strip()
        if event_type not in _EVENT_TYPE_SET:
            return None

        try:
            intensity = _clamp(getattr(event, "intensity", 0.5), 0.0, 1.0)
        except (TypeError, ValueError):
            intensity = 0.5
        try:
            priority = int(getattr(event, "priority", 5))
        except (TypeError, ValueError):
            priority = 5
        priority = max(PRIORITY_MIN, min(PRIORITY_MAX, priority))

        try:
            ttl_bars = max(0, int(getattr(event, "ttl_bars", 4)))
        except (TypeError, ValueError):
            ttl_bars = 4

        payload = getattr(event, "payload", None)
        payload = dict(payload) if isinstance(payload, dict) else {}
        try:
            created_at = float(getattr(event, "created_at", 0.0) or now)
        except (TypeError, ValueError):
            created_at = now

        return ControlEvent(
            event_type=event_type,
            source=str(getattr(event, "source", "stub")),
            intensity=intensity,
            ttl_bars=ttl_bars,
            payload=payload,
            priority=priority,
            created_at=created_at,
        )

    def _resolve_effective_bar(
        self,
        event: ControlEvent,
        bar_index: Optional[int],
        bar: Optional[int],
    ) -> Optional[int]:
        """决定事件生效小节；早于当前小节的事件直接丢弃。"""
        raw = bar_index if bar_index is not None else bar
        if raw is None:
            for key in ("effective_bar", "at_bar", "bar_index", "bar"):
                if key in event.payload:
                    raw = event.payload[key]
                    break
        if raw is None:
            raw = self._current_bar + self.default_delay_bars

        try:
            value = int(raw)
        except (TypeError, ValueError):
            return None
        if value < 0 or value < self._current_bar:
            return None
        return value

    @staticmethod
    def _resolve_bar_arg(
        bar_index: Optional[int], bar: Optional[int], method_name: str
    ) -> int:
        raw = bar_index if bar_index is not None else bar
        if raw is None:
            raise TypeError(f"{method_name}() 需要 bar_index（或 bar=）参数")
        value = int(raw)
        if value < 0:
            raise ValueError("bar_index 不能为负数")
        return value

    def _compact_heap(self) -> None:
        """清掉因合并/消费而失效的堆项，防止长跑内存增长。"""
        if len(self._heap) <= 2 * max(1, len(self._entries)) + 32:
            return
        compacted: List[Tuple[int, int, int, int]] = []
        for priority, seq, generation, entry_id in self._heap:
            entry = self._entries.get(entry_id)
            if (
                entry is not None
                and entry.seq == seq
                and entry.generation == generation
            ):
                compacted.append((priority, seq, generation, entry_id))
        self._heap = compacted
        heapq.heapify(self._heap)


__all__ = ["EVENT_TYPES", "EventBus"]
