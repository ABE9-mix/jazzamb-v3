# -*- coding: utf-8 -*-
"""长程上下文记忆（LongContext）——跨片段记住动机、密度与音色使用。

职责：
  1. 动机登记与识别：同一动机（音程轮廓 + 节奏指纹）在全曲内复用同一 id
  2. 动机-音色绑定：motif_id -> timbre 名，保证「同一动机不换音色」
  3. 音色接力冷却：记录最近接力小节，冷却期内禁止再换
  4. 密度历史：最近片段密度，供 SongArc 收放决策参考
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Deque, Dict, List, Optional, Tuple


@dataclass
class MotifRecord:
    motif_id: str
    intervals: Tuple[int, ...]
    rhythm: Tuple[float, ...]
    first_bar: int
    timbre: str = ""
    appearances: int = 1

    def fingerprint(self) -> str:
        return f"{self.motif_id}({self.intervals})"


class LongContext:
    def __init__(self, total_bars: int = 72, history_size: int = 8):
        self.total_bars = int(total_bars)
        self.motifs: Dict[str, MotifRecord] = {}
        self.density_history: Deque[dict] = deque(maxlen=history_size)
        self.timbre_history: Deque[dict] = deque(maxlen=history_size)
        self.stage_history: List[dict] = []
        self._motif_seq = 0
        self._last_relay_bar = -999

    # ---------------- 动机 ----------------
    def register_motif(self, intervals: Tuple[int, ...], rhythm: Tuple[float, ...],
                       bar: int) -> str:
        """按音程+节奏指纹识别：已存在则复用 id，否则新建。"""
        for mid, rec in self.motifs.items():
            if rec.intervals == tuple(intervals) and rec.rhythm == tuple(rhythm):
                rec.appearances += 1
                return mid
        self._motif_seq += 1
        mid = f"M{self._motif_seq:02d}"
        self.motifs[mid] = MotifRecord(mid, tuple(intervals), tuple(rhythm), bar)
        return mid

    def bind_timbre(self, motif_id: str, timbre_name: str) -> None:
        if motif_id in self.motifs:
            self.motifs[motif_id].timbre = timbre_name

    def timbre_for_motif(self, motif_id: str) -> Optional[str]:
        rec = self.motifs.get(motif_id)
        return rec.timbre if rec and rec.timbre else None

    def is_new_motif(self, motif_id: str) -> bool:
        rec = self.motifs.get(motif_id)
        return bool(rec and rec.appearances <= 1)

    # ---------------- 音色接力冷却 ----------------
    def relay_allowed(self, bar: int, cooldown_bars: int = 16,
                      is_new_motif: bool = False, is_stage_boundary: bool = False) -> bool:
        """只有「新动机引入」或「曲式阶段边界」+ 冷却期满才允许接力。"""
        if not (is_new_motif or is_stage_boundary):
            return False
        if bar - self._last_relay_bar < cooldown_bars:
            return False
        return True

    def mark_relay(self, bar: int, from_timbre: str, to_timbre: str) -> None:
        self._last_relay_bar = int(bar)
        self.timbre_history.append(dict(bar=bar, from_timbre=from_timbre, to_timbre=to_timbre))

    # ---------------- 记录 ----------------
    def record_segment(self, bar_start: int, bar_end: int, stage: str,
                       density: float, lead_timbre: str, motif_id: str = "") -> None:
        self.density_history.append(dict(bar_start=bar_start, bar_end=bar_end,
                                         stage=stage, density=round(float(density), 3)))
        self.stage_history.append(dict(stage=stage, bars=f"{bar_start}-{bar_end}",
                                       density=round(float(density), 3),
                                       lead=lead_timbre, motif=motif_id))

    def density_trend(self) -> List[float]:
        return [d["density"] for d in self.density_history]

    def summary(self) -> dict:
        return dict(total_bars=self.total_bars,
                    motifs={k: dict(intervals=v.intervals, rhythm=v.rhythm,
                                    first_bar=v.first_bar, timbre=v.timbre,
                                    appearances=v.appearances) for k, v in self.motifs.items()},
                    density_history=list(self.density_history),
                    timbre_history=list(self.timbre_history),
                    stage_history=list(self.stage_history))
