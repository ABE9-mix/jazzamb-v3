# -*- coding: utf-8 -*-
"""统一指挥事件总线（Conductor）—— 结构推进 / 高光 / 通道启停 / 事件。

指挥器按「小节」驱动：
  - 根据 ArrangementPlan 的当前 section，设置各通道 mute/gain（引入/退出）
  - lead 在 intro/build 段延迟引入（句法引导）
  - 高光段（peak）：spotlight 通道增益提升，其他通道避让（0.65）
  - 外部事件（trigger_improv/spotlight/style_change）走统一事件队列，在小节边界生效
"""
from __future__ import annotations

import sys
import os
from collections import deque
from typing import Dict, List, Optional

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(BASE, "src"))

import numpy as np

from jazzamb.core.stem_rack import ROLES, StemRack
from jazzamb.engine.arrangement import ArrangementPlan, ArrangementSection


class Conductor:
    def __init__(self, plan: ArrangementPlan, rack: StemRack, bpm: float):
        self.plan = plan
        self.rack = rack
        self.bpm = float(bpm)
        self.log: List[dict] = []
        self.events: deque = deque()
        self.spotlight_override: Optional[str] = None

    # ---------------- 事件 ----------------
    def push_event(self, event_type: str, payload: Optional[dict] = None):
        self.events.append(dict(type=event_type, payload=payload or {}))

    def _apply_events(self, bar: int):
        while self.events:
            ev = self.events.popleft()
            if ev["type"] == "spotlight":
                self.spotlight_override = ev["payload"].get("role", "lead")
            elif ev["type"] == "trigger_improv":
                self.spotlight_override = ev["payload"].get("role", "lead")

    # ---------------- 逐小节调度 ----------------
    def on_bar(self, bar: int) -> dict:
        sec = self.plan.section_at(bar)
        self._apply_events(bar)
        active = []
        for role in ROLES:
            is_active = role in sec.active_roles
            # lead 句法引入：本段开头 N 小节不启用
            if role == "lead" and bar < sec.bar_start + sec.lead_intro_bars:
                is_active = False
            ch = self.rack.channels[role]
            ch.mute = not is_active
            ch.gain = 1.0 if is_active else 0.0
            if is_active:
                active.append(role)
        # 高光：spotlight 提升，其他避让
        spot = self.spotlight_override or sec.spotlight_role
        if spot and spot in active:
            self.rack.set_gain(spot, 1.0)
            for r in active:
                if r != spot:
                    self.rack.set_gain(r, 0.65)
        entry = dict(bar=bar, section=sec.index, stage=sec.stage,
                     active=active, spotlight=spot if spot in active else None,
                     density=sec.density)
        self.log.append(entry)
        return entry

    # ---------------- 渲染 ----------------
    def render_bars(self, bars: int) -> np.ndarray:
        spb = 60.0 / self.bpm
        blocks = []
        for i in range(bars):
            bar = i + 1
            self.on_bar(bar)
            blocks.append(self.rack.render(4.0 * spb))
        return np.concatenate(blocks, axis=0) if blocks else np.zeros((0, 2), dtype=np.float32)

    def summary(self) -> dict:
        # 压缩连续相同调度
        compressed = []
        for e in self.log:
            if compressed and compressed[-1]["stage"] == e["stage"] and \
               compressed[-1]["active"] == e["active"] and compressed[-1]["spotlight"] == e["spotlight"]:
                compressed[-1]["bar_end"] = e["bar"]
            else:
                compressed.append(dict(bar_start=e["bar"], bar_end=e["bar"],
                                       stage=e["stage"], active=e["active"],
                                       spotlight=e["spotlight"], density=e["density"]))
        return dict(bars=len(self.log), schedule=compressed)
