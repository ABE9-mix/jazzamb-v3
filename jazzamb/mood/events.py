# -*- coding: utf-8 -*-
"""外部生活事件契约与统一入口（第二部分）。

定义 AmbientEvent，并把外部事件平滑映射为「短期氛围参数偏移」或
「主动触发一次高光窗口」。所有效果带 ttl_bars，随小节线性衰减回到 0，
保证不突变、在小节边界平滑生效。

本模块只提供事件→偏移的映射，不直接生成音符：生成层读取
`current_event_offsets()` 叠加到 MusicalParams 即可。

# TODO: 后续接入完整 Home Assistant 事件订阅 / Webhook 适配
（当前仅保留 stub 接收口与模拟调用入口，不引入 HA 依赖）
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional

EVENT_TYPES = (
    "people_increased",
    "people_decreased",
    "window_opened",
    "window_closed",
    "custom",
)


@dataclass
class AmbientEvent:
    """标准外部事件。"""
    event_type: str = "custom"
    source: str = "stub"
    intensity: float = 0.5          # 0.0 ~ 1.0
    ttl_bars: int = 4               # 影响持续小节数，到期平滑回落
    payload: Dict = field(default_factory=dict)


@dataclass
class _ActiveEffect:
    energy_delta: float = 0.0
    airiness_delta: float = 0.0
    warmth_delta: float = 0.0
    tension_delta: float = 0.0
    trigger_spotlight: bool = False
    ttl_bars: int = 4
    bars_left: int = 4

    def faded(self) -> "_ActiveEffect":
        """按剩余小节比例线性衰减后的瞬时偏移。"""
        fade = max(0.0, self.bars_left / max(1, self.ttl_bars))
        return _ActiveEffect(
            energy_delta=self.energy_delta * fade,
            airiness_delta=self.airiness_delta * fade,
            warmth_delta=self.warmth_delta * fade,
            tension_delta=self.tension_delta * fade,
            trigger_spotlight=self.trigger_spotlight,
            ttl_bars=self.ttl_bars,
            bars_left=self.bars_left,
        )


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, float(value)))


def _map_event(event: AmbientEvent) -> Optional[_ActiveEffect]:
    """事件 → 短期偏移（未乘 intensity 的基准量在下面统一乘）。"""
    t = event.event_type
    k = _clamp(event.intensity)
    ttl = max(1, int(event.ttl_bars))

    if t == "people_increased":
        # 人变多：适度提升活力，强度高时触发短高光
        return _ActiveEffect(0.12 * k, -0.10 * k, 0.0, 0.05 * k,
                             trigger_spotlight=(k >= 0.5), ttl_bars=ttl, bars_left=ttl)
    if t == "people_decreased":
        # 人变少：收敛、更留白
        return _ActiveEffect(-0.10 * k, 0.14 * k, 0.03 * k, -0.03 * k,
                             trigger_spotlight=False, ttl_bars=ttl, bars_left=ttl)
    if t == "window_opened":
        # 开窗：更通透、更呼吸
        return _ActiveEffect(0.03 * k, 0.16 * k, -0.06 * k, -0.04 * k,
                             trigger_spotlight=False, ttl_bars=ttl, bars_left=ttl)
    if t == "window_closed":
        # 关窗：收紧、更暖
        return _ActiveEffect(-0.02 * k, -0.10 * k, 0.05 * k, 0.02 * k,
                             trigger_spotlight=False, ttl_bars=ttl, bars_left=ttl)
    # custom：从 payload 读显式偏移
    p = event.payload or {}

    def g(key: str) -> float:
        try:
            return float(p.get(key, 0.0))
        except (TypeError, ValueError):
            return 0.0

    return _ActiveEffect(g("energy_delta") * k, g("airiness_delta") * k,
                         g("warmth_delta") * k, g("tension_delta") * k,
                         trigger_spotlight=bool(p.get("trigger_spotlight", False)),
                         ttl_bars=ttl, bars_left=ttl)


class AmbientEventBus:
    """维护活跃事件效果，按小节衰减。"""

    def __init__(self) -> None:
        self.effects: List[_ActiveEffect] = []
        self.history: List[dict] = []

    def handle(self, event: AmbientEvent) -> dict:
        effect = _map_event(event)
        if effect is not None:
            self.effects.append(effect)
        self.history.append(dict(
            event_type=event.event_type, source=event.source,
            intensity=event.intensity, ttl_bars=event.ttl_bars,
            mapped=None if effect is None else dict(
                energy_delta=round(effect.energy_delta, 4),
                airiness_delta=round(effect.airiness_delta, 4),
                warmth_delta=round(effect.warmth_delta, 4),
                tension_delta=round(effect.tension_delta, 4),
                trigger_spotlight=effect.trigger_spotlight),
            ts=round(time.time(), 3)))
        del self.history[:-50]
        return self.snapshot()

    def tick(self, bars: int = 1) -> None:
        for e in self.effects:
            e.bars_left -= bars
        self.effects = [e for e in self.effects if e.bars_left > 0]

    def offsets(self) -> Dict[str, float]:
        """当前聚合偏移（已按 ttl 衰减）。spotlight∈0..1 表示高光触发强度。"""
        agg = dict(energy=0.0, airiness=0.0, warmth=0.0, tension=0.0, spotlight=0.0)
        for e in self.effects:
            f = e.faded()
            agg["energy"] += f.energy_delta
            agg["airiness"] += f.airiness_delta
            agg["warmth"] += f.warmth_delta
            agg["tension"] += f.tension_delta
            if e.trigger_spotlight:
                agg["spotlight"] = max(agg["spotlight"], max(0.0, e.bars_left / max(1, e.ttl_bars)))
        return {k: round(v, 4) for k, v in agg.items()}

    def snapshot(self) -> dict:
        return dict(
            strength=len(self.effects),
            offsets=self.offsets(),
            active=[dict(energy_delta=round(e.faded().energy_delta, 4),
                         airiness_delta=round(e.faded().airiness_delta, 4),
                         warmth_delta=round(e.faded().warmth_delta, 4),
                         tension_delta=round(e.faded().tension_delta, 4),
                         trigger_spotlight=e.trigger_spotlight,
                         ttl_bars=e.ttl_bars, bars_left=e.bars_left) for e in self.effects],
            last=self.history[-1] if self.history else None,
        )


# --------------------------------------------------------------------------- #
# 模块级默认实例 + 契约函数
# --------------------------------------------------------------------------- #
_DEFAULT_BUS = AmbientEventBus()


def handle_ambient_event(event: AmbientEvent) -> dict:
    """统一入口：处理一个外部事件，返回当前效果快照。"""
    return _DEFAULT_BUS.handle(event)


def current_event_offsets() -> Dict[str, float]:
    """生成层读取：当前应叠加到 MusicalParams 的偏移。"""
    return _DEFAULT_BUS.offsets()


def tick_event_bus(bars: int = 1) -> None:
    """每推进一个小节调用一次，让效果平滑回落。"""
    _DEFAULT_BUS.tick(bars)


def reset_event_bus() -> None:
    global _DEFAULT_BUS
    _DEFAULT_BUS = AmbientEventBus()


def stub_receive(events: List[AmbientEvent]) -> dict:
    """最小占位接收口：模拟一批事件同时到达。"""
    snaps = [handle_ambient_event(e) for e in events]
    return dict(handled=len(snaps), snapshots=snaps)
