# -*- coding: utf-8 -*-
"""艺术审美后处理管线（ArtisticPostProcessor）。

取代死板音阶锁死，用「人类演奏约束」过滤模型原始输出：
  1. 音域保护：主奏严格 [55, 84]（G3~C6），超界按八度折叠
  2. 大跳抑制：>12 半音折叠；连续两次 >7 半音拉回级进/三度
  3. 连击合并：连续 4 个以上十六分音符概率合并为长音
  4. 句尾呼吸：每 2~4 小节末尾保留自然的悬停/长音
  5. 重复抑制（repetition_penalty 的后处理等价）：相同音型连续出现时做变奏
"""
from __future__ import annotations

import random
from typing import List, Tuple

from jazzamb.contracts import MusicalParams, NoteEvent

LO, HI = 55, 84  # G3 ~ C6


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


class ArtisticPostProcessor:
    def __init__(self, params: MusicalParams, seed: int = 0):
        self.params = params
        self.rng = random.Random(seed)

    # ---------------- 1) 音域保护 ----------------
    def _range_fold(self, events: List[NoteEvent]) -> List[NoteEvent]:
        out = []
        for e in events:
            p = int(e.pitch)
            while p < LO:
                p += 12
            while p > HI:
                p -= 12
            p = _clamp(p, LO, HI)
            out.append(NoteEvent(e.beat, p, e.duration, e.velocity, e.bus, e.voice))
        return out

    # ---------------- 2) 大跳抑制 ----------------
    def _leap_guard(self, events: List[NoteEvent]) -> List[NoteEvent]:
        """只对「旋律线」做跳进限制：每拍取最高音为旋律音，同拍和声内音不动。"""
        if len(events) < 2:
            return events
        out = list(events)
        by_beat: dict = {}
        for i, e in enumerate(out):
            by_beat.setdefault(e.beat, []).append(i)

        prev_pitch = None
        prev_leap = 0
        for beat in sorted(by_beat):
            idxs = by_beat[beat]
            top = max(idxs, key=lambda i: out[i].pitch)   # 该拍旋律音（最高）
            e = out[top]
            if prev_pitch is not None:
                leap = e.pitch - prev_pitch
                new_pitch = e.pitch
                if abs(leap) > 12:
                    new_pitch = prev_pitch + (12 if leap > 0 else -12)
                elif abs(leap) > 7 and abs(prev_leap) > 7:
                    new_pitch = prev_pitch + (3 if leap > 0 else -3)
                new_pitch = _clamp(new_pitch, LO, HI)
                out[top] = NoteEvent(e.beat, new_pitch, e.duration, e.velocity, e.bus, e.voice)
                prev_leap = new_pitch - prev_pitch
                prev_pitch = new_pitch
            else:
                prev_pitch = e.pitch
        return out

    # ---------------- 3) 连击合并 ----------------
    def _merge_runs(self, events: List[NoteEvent], max_run: int = 4) -> List[NoteEvent]:
        out = []
        run = 0
        for e in events:
            if e.duration <= 0.28:
                run += 1
            else:
                run = 0
            if run > max_run and self.rng.random() < 0.7:
                # 合并：延长上一个音，丢弃当前
                prev = out[-1]
                out[-1] = NoteEvent(prev.beat, prev.pitch,
                                    round(prev.duration + e.duration, 4),
                                    prev.velocity, prev.bus, prev.voice)
                run = 0
                continue
            out.append(e)
        return out

    # ---------------- 4) 句尾呼吸 ----------------
    def _breath_tails(self, events: List[NoteEvent], bars: int) -> List[NoteEvent]:
        """每 2 小节末尾强制截短（含跨小节长音），保留自然的悬停呼吸。"""
        if not events:
            return events
        out = []
        for e in events:
            bar = int(e.beat // 4)
            if bar % 2 == 1:
                limit = bar * 4 + 3.6          # 第 2/4/... 小节 3.6 拍后留白 0.4 拍
                if e.beat + e.duration > limit:
                    new_dur = round(limit - e.beat, 4)
                    if new_dur <= 0.05:
                        continue
                    out.append(NoteEvent(e.beat, e.pitch, new_dur,
                                         e.velocity, e.bus, e.voice))
                    continue
            out.append(e)
        return out

    # ---------------- 5) 重复音型抑制 ----------------
    def _suppress_repeats(self, events: List[NoteEvent]) -> List[NoteEvent]:
        """检测连续 3 个以上相同音程轮廓，做级进变奏（repetition_penalty=1.18 的后处理等价）。"""
        if len(events) < 6:
            return events
        out = list(events)
        i = 1
        while i < len(out) - 2:
            a = out[i].pitch - out[i - 1].pitch
            b = out[i + 1].pitch - out[i].pitch
            c = out[i + 2].pitch - out[i + 1].pitch
            if a == b == c and a != 0:
                e = out[i + 2]
                out[i + 2] = NoteEvent(e.beat, _clamp(e.pitch - (1 if a > 0 else -1), LO, HI),
                                       e.duration, e.velocity, e.bus, e.voice)
            i += 1
        return out

    # ---------------- 主入口 ----------------
    def process(self, events: List[NoteEvent], bars: int = 4) -> List[NoteEvent]:
        e = self._range_fold(events)
        e = self._leap_guard(e)
        e = self._merge_runs(e)
        e = self._suppress_repeats(e)
        e = self._leap_guard(e)   # 二次保护：重复抑制的 ±1 变奏可能把 12 变 13
        e = self._breath_tails(e, bars)
        e.sort(key=lambda n: (n.beat, n.pitch))
        return e

    # ---------------- 指标 ----------------
    @staticmethod
    def stats(events: List[NoteEvent], bars: int) -> dict:
        if not events:
            return dict(count=0, max_leap=0, range=(0, 0), rest_ratio=1.0, long_note_ratio=0.0)
        # 旋律线 = 每拍最高音（同拍和声内音不参与跳进统计）
        by_beat = {}
        for e in sorted(events, key=lambda x: (x.beat, -x.pitch)):
            if e.beat not in by_beat:
                by_beat[e.beat] = e
        melody = [by_beat[b] for b in sorted(by_beat)]
        ps = [e.pitch for e in melody]
        leaps = [abs(ps[i + 1] - ps[i]) for i in range(len(ps) - 1)] or [0]
        total = bars * 4.0
        # 覆盖
        intervals = sorted((e.beat, min(total, e.beat + e.duration)) for e in events)
        covered = 0.0
        cs = ce = None
        for s, t in intervals:
            if t <= s:
                continue
            if cs is None:
                cs, ce = s, t
            elif s <= ce + 1e-9:
                ce = max(ce, t)
            else:
                covered += ce - cs
                cs, ce = s, t
        if cs is not None:
            covered += ce - cs
        long_notes = sum(1 for e in events if e.duration >= 1.0)
        return dict(count=len(events), max_leap=max(leaps),
                    range=(min(ps), max(ps)),
                    rest_ratio=round(1 - covered / max(1e-9, total), 3),
                    long_note_ratio=round(long_notes / max(1, len(events)), 3))
