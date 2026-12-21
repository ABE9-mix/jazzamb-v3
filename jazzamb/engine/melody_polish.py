# -*- coding: utf-8 -*-
"""旋律审美优化（MelodyPolisher）—— 针对「不好听」的四维修复：

1. 和弦强拍咬合（Chord-Tone Anchoring）
   强拍（第 1/3 拍）音若不在当前小节和弦的 pitch classes 内，
   向最近的 chord tone 移动（<= 2 半音），保证强拍不"顶"。
2. 句法轮廓（Contour）
   每 4 小节一句，按 arch / wave / descending 模板把音高向目标包络靠拢，
   形成可听的起伏弧线，而不是随机散点。
3. 动机呼应与克制变奏（Motif Echo）
   每 8 小节：第 1-2 小节动机 → 第 3-4 小节移调重复 → 第 5-6 小节微变奏
   → 第 7-8 小节尾句下行呼应。
4. 节奏律动咬合（Rhythmic Lock）
   强拍起音对齐到整拍/半拍网格，减少与鼓/贝斯的相位打架。

所有调整都限制在 ±2~3 半音内，优先保留原动机轮廓，不做硬改。
"""
from __future__ import annotations

import random
from typing import Dict, List, Optional, Sequence, Tuple

from jazzamb.contracts import MusicalParams, NoteEvent
from jazzamb.engine.harmony import progression_for


def _pc(pitch: int) -> int:
    return int(pitch) % 12


def _nearest_chord_tone(pitch: int, chord_pcs: Sequence[int], max_move: int = 2) -> Optional[int]:
    """在 max_move 半音内找最近的 chord tone；找不到返回 None。"""
    best = None
    best_dist = 999
    for pc in chord_pcs:
        # 找与当前 pitch 同 octave 附近最近的该 pc
        base = (pitch // 12) * 12 + pc
        for cand in (base - 12, base, base + 12):
            d = abs(cand - pitch)
            if d <= max_move and d < best_dist:
                best = cand
                best_dist = d
    return best


class MelodyPolisher:
    def __init__(self, params: MusicalParams, bars: int, seed: int = 0):
        self.params = params
        self.bars = int(bars)
        # 和声方向：按 params.progression_id 选池（缺省 core，旧行为不变）
        self.chords = progression_for(params.style, bars, getattr(params, "progression_id", "core") or "core")
        self.rng = random.Random(seed)
        self.adjust_log: List[dict] = []

    # ---------------- 0) 空小节补句（避免断片） ----------------
    def fill_empty_bars(self, events: List[NoteEvent]) -> List[NoteEvent]:
        """空小节补一个动机音（每小节至少 1 个音），保证乐句不断片。"""
        out = list(events)
        for bar in range(self.bars):
            start = bar * 4.0
            ns = [e for e in out if start <= e.beat < start + 4.0]
            if ns:
                continue
            prev = [e for e in out if e.beat < start]
            if not prev:
                continue
            src = prev[-1]
            step = 1 if bar % 2 == 0 else -1
            chord = self.chords[min(len(self.chords) - 1, bar)]
            pcs = chord.pitch_classes()
            pitch = src.pitch + step
            if _pc(pitch) not in pcs:
                cand = _nearest_chord_tone(pitch, pcs, max_move=2)
                pitch = cand if cand is not None else pitch
            out.append(NoteEvent(start + 1.0, pitch, 0.75, 68, src.bus, src.voice))
        out.sort(key=lambda x: (x.beat, x.pitch))
        return out

    # ---------------- 1) 强拍和弦咬合 ----------------
    def anchor_chord_tones(self, events: List[NoteEvent]) -> List[NoteEvent]:
        out: List[NoteEvent] = []
        for e in events:
            bar = int(e.beat // 4)
            bar = max(0, min(len(self.chords) - 1, bar))
            chord = self.chords[bar]
            pcs = chord.pitch_classes()
            strong = (abs(e.beat % 4.0) < 0.25) or (abs(e.beat % 4.0 - 2.0) < 0.25)
            if strong and _pc(e.pitch) not in pcs:
                cand = _nearest_chord_tone(e.pitch, pcs, max_move=2)
                if cand is not None and cand != e.pitch:
                    self.adjust_log.append(dict(kind="anchor", beat=round(e.beat, 2),
                                                old=e.pitch, new=cand, chord=chord.name))
                    e = NoteEvent(e.beat, cand, e.duration, e.velocity, e.bus, e.voice)
            out.append(e)
        return out

    # ---------------- 2) 句法轮廓 ----------------
    def shape_contour(self, events: List[NoteEvent]) -> List[NoteEvent]:
        if not events:
            return events
        phrase_len = 16.0  # 4 小节（每小节 4 拍）
        out = list(events)
        n_phrases = max(1, int(self.bars // phrase_len))
        templates = ["arch", "wave", "descending"]
        for pi in range(n_phrases):
            idxs = [i for i, e in enumerate(out)
                    if pi * phrase_len <= e.beat < (pi + 1) * phrase_len]
            if len(idxs) < 3:
                continue
            pitches = [out[i].pitch for i in idxs]
            lo, hi = min(pitches), max(pitches)
            if hi - lo < 3:
                continue
            tmpl = templates[pi % len(templates)]
            for k, i in enumerate(idxs):
                x = k / max(1, len(idxs) - 1)
                if tmpl == "arch":
                    w = 1.0 - abs(2.0 * x - 1.0)          # 0→1→0
                elif tmpl == "wave":
                    w = 0.5 + 0.5 * __import__("math").sin(2 * 3.14159 * x)
                else:
                    w = 1.0 - x                            # 高→低
                target = lo + w * (hi - lo)
                delta = target - out[i].pitch
                if abs(delta) > 2.0:
                    delta = 2.0 if delta > 0 else -2.0
                new_pitch = int(round(out[i].pitch + delta))
                if new_pitch != out[i].pitch:
                    out[i] = NoteEvent(out[i].beat, new_pitch, out[i].duration,
                                       out[i].velocity, out[i].bus, out[i].voice)
        return out

    # ---------------- 3) 动机呼应与变奏 ----------------
    def motif_echo(self, events: List[NoteEvent]) -> List[NoteEvent]:
        if not events:
            return events
        unit = 32.0  # 8 小节一个动机单元（每小节 4 拍）
        out = list(events)
        n_units = max(1, int(self.bars // unit))
        for ui in range(n_units):
            base_beat = ui * unit
            # 动机：第 1-2 小节
            motif_idx = [i for i, e in enumerate(out)
                         if base_beat <= e.beat < base_beat + 8.0]
            if len(motif_idx) < 2:
                continue
            motif = [(round(out[i].beat - base_beat, 3), out[i].pitch,
                      out[i].duration, out[i].velocity) for i in motif_idx]
            # 第 3-4 小节：移调重复（按当前和弦根音差）
            bar3 = int(base_beat + 8.0)
            chord3 = self.chords[min(len(self.chords) - 1, bar3)]
            bar1 = int(base_beat)
            chord1 = self.chords[min(len(self.chords) - 1, bar1)]
            shift = ((chord3.root - chord1.root + 6) % 12) - 6  # 最短移调
            echo_idx = [i for i, e in enumerate(out)
                        if base_beat + 8.0 <= e.beat < base_beat + 16.0]
            if echo_idx and len(motif) >= 2 and len(echo_idx) >= 2:
                # 强制用动机音程移调生成第 3-4 小节（形成可听的呼应）
                cur = motif[0][1] + shift
                for j, i in enumerate(echo_idx[:max(2, len(motif))]):
                    if j == 0:
                        cur = motif[0][1] + shift
                    else:
                        interval = motif[j % len(motif)][1] - motif[(j - 1) % len(motif)][1]
                        cur = cur + interval
                    out[i] = NoteEvent(out[i].beat, cur, out[i].duration,
                                       out[i].velocity, out[i].bus, out[i].voice)
            # 第 7-8 小节：尾句下行呼应（最后 3 个音逐级下行）
            tail_idx = [i for i, e in enumerate(out)
                        if base_beat + 24.0 <= e.beat < base_beat + 32.0]
            if len(tail_idx) >= 3:
                for j, i in enumerate(tail_idx[-3:]):
                    step = 2 - j  # 2,1,0 半音下行
                    out[i] = NoteEvent(out[i].beat, out[i].pitch - step,
                                       out[i].duration, out[i].velocity, out[i].bus, out[i].voice)
        return out

    # ---------------- 4) 节奏律动咬合 ----------------
    def lock_groove(self, events: List[NoteEvent]) -> List[NoteEvent]:
        out = []
        for e in events:
            # 强拍附近（±0.125 拍）对齐到整拍；弱拍保持
            phase = e.beat % 1.0
            new_beat = e.beat
            if abs(e.beat % 4.0) < 0.25 or abs(e.beat % 4.0 - 2.0) < 0.25:
                new_beat = round(e.beat * 2.0) / 2.0
            elif phase < 0.25:
                new_beat = float(int(e.beat))
            elif phase > 0.75:
                new_beat = float(int(e.beat) + 1)
            if new_beat != e.beat:
                out.append(NoteEvent(new_beat, e.pitch, e.duration, e.velocity, e.bus, e.voice))
            else:
                out.append(e)
        return out

    # ---------------- 总入口 ----------------
    def process(self, events: List[NoteEvent]) -> List[NoteEvent]:
        e = self.fill_empty_bars(events)
        e = self.motif_echo(e)           # 先建立动机呼应（基于干净动机）
        e = self.shape_contour(e)        # 再塑形轮廓
        e = self.lock_groove(e)
        e = self.anchor_chord_tones(e)   # 最后统一校正，保证强拍最终咬合
        e.sort(key=lambda x: (x.beat, x.pitch))
        return e

    # ---------------- 统计 ----------------
    def stats(self, events: List[NoteEvent]) -> dict:
        if not events:
            return dict(notes=0, strong_hit_rate=0.0, rest_ratio=1.0, avg_duration=0.0,
                        pitch_min=0, pitch_max=0, motif_repeats=0)
        strong = [e for e in events if abs(e.beat % 4.0) < 0.25 or abs(e.beat % 4.0 - 2.0) < 0.25]
        hits = 0
        for e in strong:
            bar = max(0, min(len(self.chords) - 1, int(e.beat // 4)))
            if _pc(e.pitch) in self.chords[bar].pitch_classes():
                hits += 1
        total_beats = self.bars * 4.0
        covered = sum(min(e.duration, 4.0) for e in events)
        durs = [e.duration for e in events]
        # 动机重复：8 小节单元内第 1-2 与第 3-4 小节音程序列相似度
        motif_repeats = 0
        for ui in range(max(1, int(self.bars // 8))):
            base = ui * 32.0
            a = [e.pitch for e in events if base <= e.beat < base + 8.0]
            b = [e.pitch for e in events if base + 8.0 <= e.beat < base + 16.0]
            if len(a) >= 2 and len(b) >= 2:
                def _dirs(seq):
                    return [1 if seq[k + 1] > seq[k] else (-1 if seq[k + 1] < seq[k] else 0)
                            for k in range(min(4, len(seq) - 1))]
                ia = _dirs(a)
                ib = _dirs(b)
                if ia and ib and sum(1 for x, y in zip(ia, ib) if x == y) >= max(1, len(ia) - 1):
                        motif_repeats += 1
        return dict(notes=len(events),
                    strong_hit_rate=round(hits / max(1, len(strong)), 3),
                    rest_ratio=round(max(0.0, 1.0 - covered / total_beats), 3),
                    avg_duration=round(sum(durs) / len(durs), 3),
                    pitch_min=min(e.pitch for e in events),
                    pitch_max=max(e.pitch for e in events),
                    motif_repeats=motif_repeats)
