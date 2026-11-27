# -*- coding: utf-8 -*-
"""整曲级时间线 / 进度弧线（SongArc）。

按约 60~90 小节（2~3 分钟）规划一首完整曲子的起承转合：
  intro → build → peak → breath → build2 → outro

对外提供：
  - stage_at(bar)     当前小节属于哪个阶段
  - density_at(bar)   该小节的节奏密度目标（0.2~0.9，收放曲线）
  - is_boundary(bar)  是否处在阶段边界（用于音色接力/段落切换）
  - summary()         阶段区间与密度区间（验收日志用）
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass
class ArcStage:
    name: str
    bar_start: int          # 1-based, inclusive
    bar_end: int            # 1-based, inclusive
    density_start: float
    density_end: float
    character: str = ""

    @property
    def bars(self) -> int:
        return self.bar_end - self.bar_start + 1

    def density_at(self, bar: int) -> float:
        if self.bars <= 1:
            return self.density_end
        t = (bar - self.bar_start) / max(1, self.bars - 1)
        t = max(0.0, min(1.0, t))
        return self.density_start + (self.density_end - self.density_start) * t


# 阶段比例与密度包络（起承转合）
_STAGE_DEFS = [
    ("intro",  0.10, 0.30, 0.42, "开场：建立调性/律动，轻巧切入"),
    ("build",  0.22, 0.48, 0.72, "推进：逐步加层，张力积累"),
    ("peak",   0.25, 0.85, 0.78, "高光：最满最亮，动机展开"),
    ("breath", 0.12, 0.26, 0.32, "呼吸：做减法，留白与悬停"),
    ("build2", 0.18, 0.60, 0.80, "再推进：变奏回归，二次高潮"),
    ("outro",  0.13, 0.34, 0.18, "收尾：渐弱收束，保留尾音"),
]


class SongArc:
    """整曲弧线：默认 72 小节（约 2.5 分钟 @ 110-120BPM）。"""

    def __init__(self, total_bars: int = 72, loop: bool = True):
        self.total_bars = max(16, int(total_bars))
        self.loop = bool(loop)
        self.stages: List[ArcStage] = self._build(self.total_bars)

    @staticmethod
    def _build(total: int) -> List[ArcStage]:
        stages: List[ArcStage] = []
        cursor = 0
        for i, (name, ratio, d0, d1, character) in enumerate(_STAGE_DEFS):
            if i == len(_STAGE_DEFS) - 1:
                bars = total - cursor
            else:
                bars = max(1, int(round(total * ratio)))
            if bars <= 0:
                continue
            stages.append(ArcStage(name, cursor + 1, cursor + bars, d0, d1, character))
            cursor += bars
        # 修正最后一段到 total
        if stages and stages[-1].bar_end != total:
            stages[-1].bar_end = total
        return stages

    # ------------------------------------------------------------------ #
    def stage_at(self, bar: int) -> ArcStage:
        b = ((bar - 1) % self.total_bars) + 1 if self.loop else max(1, min(self.total_bars, bar))
        for st in self.stages:
            if st.bar_start <= b <= st.bar_end:
                return st
        return self.stages[-1]

    def density_at(self, bar: int) -> float:
        return round(self.stage_at(bar).density_at(bar), 3)

    def is_boundary(self, bar: int) -> bool:
        """是否处于阶段切换的小节边界。"""
        st = self.stage_at(bar)
        return bar == st.bar_start or bar == st.bar_end

    def next_stage(self, bar: int) -> Optional[ArcStage]:
        st = self.stage_at(bar)
        idx = self.stages.index(st)
        return self.stages[idx + 1] if idx + 1 < len(self.stages) else None

    def finished(self, bar: int) -> bool:
        return (not self.loop) and bar > self.total_bars

    def summary(self) -> List[dict]:
        return [dict(stage=s.name, bars=f"{s.bar_start}-{s.bar_end}", count=s.bars,
                     density=f"{s.density_start:.2f}->{s.density_end:.2f}",
                     character=s.character) for s in self.stages]

    def density_curve(self, step: int = 1) -> List[tuple]:
        return [(b, self.density_at(b)) for b in range(1, self.total_bars + 1, step)]
