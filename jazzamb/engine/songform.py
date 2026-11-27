# -*- coding: utf-8 -*-
"""曲式状态机（Songform FSM）—— JazzAmbient v4.1 规范 2.2。

把「单一循环到底」升级为有起承转合的编曲推进：

    INTRO(2~4 小节)
        → GROOVE_LOOP(4~8 小节)
        → VARIATION_IMPROV(2~4 小节)       # 稳 → 亮一下 → 再稳
        → GROOVE_LOOP ...
        → TRANSITION(1~2 小节) → GROOVE_LOOP / VARIATION_IMPROV
        → OUTRO(1~2 小节)                 # 收束

驱动方式：
    fsm = SongformFSM(MusicalParams(style="jp_club_jazz", bpm=112), seed=42)
    while 演奏中:
        plan = fsm.next_plan()             # 产出 SegmentPlan
        # ……按 plan.role / plan.meta["layers"] 去 RoleCache 取片段……

事件驱动（默认对齐到下一段/下一小节线生效）：
    fsm.push_event("trigger_improv", intensity=0.9, ttl_bars=3)
    fsm.push_event("spotlight", role="improv_fill", ttl_bars=2)
    fsm.push_event("style_change", style="us_swing")
    # 或直接调用便捷方法：
    fsm.trigger_improv(); fsm.spotlight(); fsm.style_change("us_swing")

节拍约定：4/4 拍，每小节 4 拍；`SegmentPlan.bar_start` 从 1 开始，
`bar_end` 为段内最后一个小节（含），因此段长 = bar_end - bar_start + 1。
"""
from __future__ import annotations

import copy
import random
from dataclasses import replace
from typing import Any, Dict, List, Optional, Tuple

from jazzamb.contracts import (
    ControlEvent,
    MusicalParams,
    Role,
    SegmentPlan,
    SongformState,
)

__all__ = ["SongformFSM", "STATE_BAR_RANGES", "STATE_ROLE_LAYERS", "BAR_BEATS", "normalize_style"]


def _mood_bucket_for_energy(energy: float) -> str:
    """按能量值给出 low / mid / high（与 RoleCache 的情绪桶定义一致）。"""
    value = max(0.0, min(1.0, float(energy)))
    if value < 0.34:
        return "low"
    if value < 0.67:
        return "mid"
    return "high"

# 4/4 拍：每小节 4 拍
BAR_BEATS = 4

# 各曲式阶段的典型长度（小节，闭区间）
STATE_BAR_RANGES: Dict[SongformState, Tuple[int, int]] = {
    SongformState.INTRO: (2, 4),
    SongformState.GROOVE_LOOP: (4, 8),
    SongformState.VARIATION_IMPROV: (2, 4),
    SongformState.TRANSITION: (1, 2),
    SongformState.OUTRO: (1, 2),
}

# 角色 → 该段需要从 RoleCache 预取的层（第一个是主角色）
STATE_ROLE_LAYERS: Dict[SongformState, Tuple[Role, ...]] = {
    SongformState.INTRO: (Role.INTRO,),
    SongformState.GROOVE_LOOP: (Role.GROOVE_BASE, Role.MELODY_PHRASE),
    SongformState.VARIATION_IMPROV: (Role.IMPROV_FILL, Role.GROOVE_BASE, Role.MELODY_PHRASE),
    SongformState.TRANSITION: (Role.TRANSITION,),
    SongformState.OUTRO: (Role.OUTRO,),
}

# 强制进入 VARIATION_IMPROV 的事件
_IMPROV_EVENTS = {"trigger_improv", "spotlight", "rhythm_flourish", "improv"}
# 进入 TRANSITION 的事件
_STYLE_EVENTS = {"style_change", "style_switch", "style"}
# 停止/收尾事件
_OUTRO_EVENTS = {"stop", "outro", "end", "finish"}

_STYLE_ALIASES = {
    "jp": "jp_club_jazz",
    "jp_club": "jp_club_jazz",
    "jp_club_jazz": "jp_club_jazz",
    "us": "us_swing",
    "swing": "us_swing",
    "us_swing": "us_swing",
}


def normalize_style(style: str) -> str:
    """把 jp / us / swing 等简写归一为项目内标准风格名。"""
    key = str(style or "").strip().lower()
    return _STYLE_ALIASES.get(key, key or "jp_club_jazz")


class SongformFSM:
    """曲式状态机：维护小节计数，逐段产出 SegmentPlan。"""

    def __init__(
        self,
        params: Optional[MusicalParams] = None,
        style: Optional[str] = None,
        seed: Optional[int] = None,
        improv_probability: float = 0.32,
        transition_probability: float = 0.10,
        max_groove_loops_before_improv: int = 2,
        songform_override: Optional[Dict[str, int]] = None,
    ) -> None:
        if params is None:
            params = MusicalParams()
        self.params = copy.deepcopy(params)
        if style:
            self.params.style = normalize_style(style)
        self.style = normalize_style(self.params.style)

        self.improv_probability = max(0.0, min(1.0, float(improv_probability)))
        self.transition_probability = max(0.0, min(1.0, float(transition_probability)))
        self.max_groove_loops_before_improv = max(1, int(max_groove_loops_before_improv))
        self.songform_override: Dict[str, int] = dict(songform_override or {})
        self._rng = random.Random(seed)
        self.seed = seed

        self.state: SongformState = SongformState.INTRO
        self.bar_cursor: int = 0          # 已经排完的小节数（0 表示尚未开始）
        self.segment_index: int = 0
        self.finished: bool = False
        self.history: List[SegmentPlan] = []

        self._has_started = False
        self._pending_improv: Optional[ControlEvent] = None
        self._pending_style: Optional[str] = None
        self._pending_outro = False
        self._groove_loops_since_improv = 0
        self._event_log: List[Dict[str, Any]] = []

    # ------------------------------------------------------------------ #
    # 基础状态
    # ------------------------------------------------------------------ #
    @property
    def total_bars(self) -> int:
        """已经编排的总小节数。"""
        return self.bar_cursor

    @property
    def beat_cursor(self) -> int:
        """已经编排的总拍数（4/4 拍，每小节 4 拍）。"""
        return self.bar_cursor * BAR_BEATS

    @property
    def current_bar(self) -> int:
        """下一个待编排小节的 1-based 编号。"""
        return self.bar_cursor + 1

    @property
    def pending_events(self) -> Dict[str, Any]:
        """当前排队中的外部事件快照（调试用）。"""
        return {
            "improv": None if self._pending_improv is None else self._pending_improv.event_type,
            "style": self._pending_style,
            "outro": self._pending_outro,
        }

    @property
    def event_log(self) -> List[Dict[str, Any]]:
        """已接收事件的历史快照（调试/验收用）。"""
        return [dict(item) for item in self._event_log]

    def reset(self, params: Optional[MusicalParams] = None, style: Optional[str] = None) -> None:
        """重置到 INTRO 起点（保留配置或替换参数）。"""
        if params is not None:
            self.set_params(params, style=style)
        elif style is not None:
            self.style = normalize_style(style)
            self.params.style = self.style
        self.state = SongformState.INTRO
        self.bar_cursor = 0
        self.segment_index = 0
        self.finished = False
        self.history = []
        self._has_started = False
        self._pending_improv = None
        self._pending_style = None
        self._pending_outro = False
        self._groove_loops_since_improv = 0
        self._event_log = []

    def set_params(self, params: MusicalParams, style: Optional[str] = None) -> None:
        """更新当前参数（不重置曲式进度）。"""
        new_params = copy.deepcopy(params)
        new_params.style = normalize_style(style or new_params.style or self.style)
        self.params = new_params
        self.style = new_params.style

    def snapshot(self) -> Dict[str, Any]:
        """状态快照（日志/测试用）。"""
        return {
            "state": self.state.value,
            "bar_cursor": self.bar_cursor,
            "segment_index": self.segment_index,
            "finished": self.finished,
            "style": self.style,
            "bpm": self.params.bpm,
            "pending": self.pending_events,
        }

    # ------------------------------------------------------------------ #
    # 事件
    # ------------------------------------------------------------------ #
    def push_event(self, event: Any, **kwargs: Any) -> None:
        """推入一个事件（ControlEvent / dict / 事件名字符串）。

        字符串形式支持关键字参数，例如：
            push_event("trigger_improv", intensity=0.9, ttl_bars=3)
            push_event("style_change", style="us_swing")
        """
        ev = self._coerce_event(event, kwargs)
        etype = ev.event_type.strip().lower()
        if not etype:
            raise ValueError("事件缺少 event_type")

        if etype in _IMPROV_EVENTS:
            # 强制下一段进入 VARIATION_IMPROV（若事件发生在 VARIATION 内部，则下一轮再发挥）
            self._pending_improv = ev
        elif etype in _STYLE_EVENTS:
            raw_style = (
                ev.payload.get("style")
                or ev.payload.get("new_style")
                or ev.payload.get("target_style")
                or ev.payload.get("target")
            )
            if not raw_style:
                raise ValueError("style_change 事件缺少 payload['style']")
            self._pending_style = normalize_style(str(raw_style))
        elif etype in _OUTRO_EVENTS:
            self._pending_outro = True
        elif etype == "bpm_change":
            bpm = ev.payload.get("bpm", ev.payload.get("value"))
            if bpm is not None:
                self.params.bpm = int(round(float(bpm)))
        elif etype in ("mood_update", "preset_apply", "params_update"):
            self._apply_param_payload(ev.payload)
        # 环境事件（people_increased / window_opened 等）此处只记录，
        # 由上层 MoodMapper / 事件总线决定参数偏移；曲式层保留事件痕迹。

        self._event_log.append(
            {
                "event_type": etype,
                "source": ev.source,
                "intensity": ev.intensity,
                "ttl_bars": ev.ttl_bars,
                "payload": dict(ev.payload),
                "bar_cursor": self.bar_cursor,
            }
        )

    def handle_event(self, event: Any, **kwargs: Any) -> None:
        """push_event 的语义化别名（事件总线对接用）。"""
        self.push_event(event, **kwargs)

    def _coerce_event(self, event: Any, extra: Dict[str, Any]) -> ControlEvent:
        """把三种输入统一成 ControlEvent。"""
        if isinstance(event, ControlEvent):
            return event
        if isinstance(event, dict):
            data = dict(event)
            etype = str(data.pop("event_type", data.pop("type", "")))
            payload = dict(data.pop("payload", {}) or {})
            source = str(data.pop("source", "songform"))
            intensity = float(data.pop("intensity", extra.get("intensity", 0.6)))
            ttl_bars = int(data.pop("ttl_bars", extra.get("ttl_bars", 4)))
            priority = int(data.pop("priority", 5))
            payload.update(data)
            return ControlEvent(
                event_type=etype,
                source=source,
                intensity=intensity,
                ttl_bars=ttl_bars,
                payload=payload,
                priority=priority,
            )
        # 字符串
        payload = dict(extra.get("payload", {}) or {})
        intensity = float(extra.get("intensity", payload.pop("intensity", 0.6)))
        ttl_bars = int(extra.get("ttl_bars", payload.pop("ttl_bars", 4)))
        for key in ("style", "new_style", "bpm", "role"):
            if key in extra and key not in payload:
                payload[key] = extra[key]
        return ControlEvent(
            event_type=str(event),
            source=str(extra.get("source", "songform")),
            intensity=intensity,
            ttl_bars=ttl_bars,
            payload=payload,
        )

    def _apply_param_payload(self, payload: Dict[str, Any]) -> None:
        """把事件 payload 中的参数增量写入当前 MusicalParams。"""
        if not payload:
            return
        if isinstance(payload.get("params"), dict):
            payload = payload["params"]
        if "style" in payload:
            self.params.style = normalize_style(str(payload["style"]))
            self.style = self.params.style
        for name in ("bpm", "swing", "density", "airiness", "warmth", "tension", "bars_per_segment"):
            if name in payload:
                value = payload[name]
                if name == "bpm":
                    self.params.bpm = int(round(float(value)))
                else:
                    setattr(self.params, name, float(value))

    # 便捷方法 ---------------------------------------------------------- #
    def trigger_improv(self, intensity: float = 0.85, bars: int = 3, **payload: Any) -> None:
        """下一段强制即兴/节奏发挥。"""
        self.push_event(
            ControlEvent(
                event_type="trigger_improv",
                source="songform",
                intensity=float(intensity),
                ttl_bars=int(bars),
                payload=dict(payload),
            )
        )

    def spotlight(self, role: str = "improv_fill", intensity: float = 0.9, bars: int = 2) -> None:
        """聚光灯：让即兴声部短暂站到前台。"""
        self.push_event(
            ControlEvent(
                event_type="spotlight",
                source="songform",
                intensity=float(intensity),
                ttl_bars=int(bars),
                payload={"role": role},
            )
        )

    def style_change(self, new_style: str, bars: Optional[int] = None) -> None:
        """风格切换：下一段进入 TRANSITION。"""
        payload: Dict[str, Any] = {"style": normalize_style(new_style)}
        if bars is not None:
            payload["bars"] = int(bars)
        self.push_event(ControlEvent(event_type="style_change", source="songform", payload=payload))

    def request_outro(self) -> None:
        """请求收束：下一段进入 OUTRO。"""
        self.push_event("stop")

    # ------------------------------------------------------------------ #
    # 编排
    # ------------------------------------------------------------------ #
    def next_plan(
        self,
        params: Optional[MusicalParams] = None,
        event: Any = None,
    ) -> SegmentPlan:
        """产出下一段 SegmentPlan，并推进内部小节计数。"""
        if event is not None:
            self.push_event(event)
        if params is not None:
            self.set_params(params)
        if self.finished:
            raise StopIteration("曲式已进入 OUTRO，演奏结束")

        state, reason = self._decide_state()
        bars = self._decide_bars(state)
        bar_start = self.bar_cursor + 1
        bar_end = self.bar_cursor + bars

        # 风格切换发生在 TRANSITION 段：本段使用新风格，meta 记录 from/to
        transition_meta: Dict[str, Any] = {}
        plan_style = self.style
        if state == SongformState.TRANSITION and self._pending_style:
            transition_meta = {"from_style": self.style, "to_style": self._pending_style}
            plan_style = self._pending_style
            self.style = plan_style
            self.params.style = plan_style

        plan_params = replace(
            self.params,
            style=plan_style,
            bars_per_segment=bars,
        )

        role_layers = STATE_ROLE_LAYERS[state]
        role = role_layers[0]
        meta: Dict[str, Any] = {
            "segment_index": self.segment_index,
            "reason": reason,
            "bar_start": bar_start,
            "bar_end": bar_end,
            "bar_start_index": bar_start - 1,
            "bar_end_index": bar_end - 1,
            "beat_start": (bar_start - 1) * BAR_BEATS,
            "beat_end": bar_end * BAR_BEATS,
            "bpm": plan_params.bpm,
            "mood_bucket": _mood_bucket_for_energy(self._energy()),
            "layers": [r.value for r in role_layers],
            "rhythm_flourish": state == SongformState.VARIATION_IMPROV,
            "melody_variation": state
            in (SongformState.VARIATION_IMPROV, SongformState.GROOVE_LOOP),
            "melody_focus": state == SongformState.GROOVE_LOOP and self.segment_index % 2 == 1,
        }
        if transition_meta:
            meta.update(transition_meta)
        if state == SongformState.VARIATION_IMPROV and self._pending_improv is not None:
            ev = self._pending_improv
            meta.update(
                {
                    "event_type": ev.event_type,
                    "event_source": ev.source,
                    "intensity": ev.intensity,
                    "spotlight": ev.event_type == "spotlight",
                }
            )
        if state == SongformState.OUTRO:
            meta["final"] = True

        plan = SegmentPlan(
            state=state,
            role=role,
            bars=bars,
            style=plan_style,
            params=plan_params,
            bar_start=bar_start,
            bar_end=bar_end,
            meta=meta,
        )

        # 消费事件 / 更新内部计数器
        if state == SongformState.VARIATION_IMPROV:
            self._pending_improv = None
            self._groove_loops_since_improv = 0
        elif state == SongformState.TRANSITION:
            self._pending_style = None
        elif state == SongformState.GROOVE_LOOP:
            self._groove_loops_since_improv += 1
        elif state == SongformState.OUTRO:
            self.finished = True

        self.state = state
        self._has_started = True
        self.bar_cursor += bars
        self.segment_index += 1
        self.history.append(plan)
        return plan

    # ------------------------------------------------------------------ #
    # 内部决策
    # ------------------------------------------------------------------ #
    def _decide_state(self) -> Tuple[SongformState, str]:
        """根据当前状态、待处理事件与概率决定下一段曲式。"""
        if not self._has_started:
            # 冷启动默认从 INTRO 起手；若首个 next_plan 前已有明确事件，则事件优先。
            if self._pending_outro:
                return SongformState.OUTRO, "stop_requested"
            if self._pending_style:
                return SongformState.TRANSITION, "style_change"
            if self._pending_improv is not None:
                return SongformState.VARIATION_IMPROV, "forced_improv"
            return SongformState.INTRO, "initial_intro"

        current = self.state
        if current == SongformState.OUTRO:
            return SongformState.OUTRO, "already_outro"

        # 收束优先；其次风格切换（必须走 TRANSITION）
        if self._pending_outro:
            return SongformState.OUTRO, "stop_requested"
        if self._pending_style:
            return SongformState.TRANSITION, "style_change"
        # 强制即兴事件：无论当前处于哪个阶段，下一段都进入 VARIATION_IMPROV
        if self._pending_improv is not None:
            return SongformState.VARIATION_IMPROV, "forced_improv"

        if current == SongformState.INTRO:
            return SongformState.GROOVE_LOOP, "intro_complete"

        if current == SongformState.GROOVE_LOOP:
            if self._groove_loops_since_improv >= self.max_groove_loops_before_improv:
                return SongformState.VARIATION_IMPROV, "improv_cycle"
            roll = self._rng.random()
            if roll < self.improv_probability:
                return SongformState.VARIATION_IMPROV, "probability_improv"
            if roll < self.improv_probability + self.transition_probability:
                return SongformState.TRANSITION, "probability_transition"
            return SongformState.GROOVE_LOOP, "groove_repeat"

        if current == SongformState.VARIATION_IMPROV:
            return SongformState.GROOVE_LOOP, "variation_complete"

        if current == SongformState.TRANSITION:
            if self._pending_improv is not None:
                return SongformState.VARIATION_IMPROV, "transition_to_improv"
            return SongformState.GROOVE_LOOP, "transition_complete"

        return SongformState.GROOVE_LOOP, "fallback_groove"

    def _decide_bars(self, state: SongformState) -> int:
        """决定该段小节数：典型区间 + StyleBlueprint 覆盖 + 事件指定长度。"""
        low, high = STATE_BAR_RANGES[state]
        so = getattr(self, "songform_override", {}) or {}
        key = {
            SongformState.INTRO: ("intro", "intro"),
            SongformState.GROOVE_LOOP: ("groove_min", "groove_max"),
            SongformState.VARIATION_IMPROV: ("improv_min", "improv_max"),
            SongformState.TRANSITION: ("transition", "transition"),
        }.get(state)
        if key and key[0] in so:
            low = int(so[key[0]])
            high = int(so.get(key[1], low))
            if high < low:
                high = low
        if state == SongformState.VARIATION_IMPROV and self._pending_improv is not None:
            ev = self._pending_improv
            requested = ev.payload.get("bars", ev.ttl_bars)
            try:
                requested_int = int(requested)
            except (TypeError, ValueError):
                requested_int = high
            return max(2, min(4, requested_int))
        return self._rng.randint(low, high)

    def _energy(self) -> float:
        """从当前参数估算能量（用于 mood_bucket）。"""
        return max(0.0, min(1.0, (float(self.params.density) + float(self.params.tension)) / 2.0))
