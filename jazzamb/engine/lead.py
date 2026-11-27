# -*- coding: utf-8 -*-
"""高留白主奏旋律层（Lead & Motif Bus）—— v4.1 艺术化旋律约束版

在 v3「主题动机 + 戏剧留白 + 自然节奏」基础上，按规范 2.6 重写旋律护栏：

1. **软边界音域折返**
   舒适音域 52~88（E3~E6），VARIATION_IMPROV 高光窗口允许到 91（G6）。
   越界时用完整 ±12 八度折叠，不做边界硬钳位——越界音不会全部撞回 52 或 88。

2. **反 A-B-A-B 两音循环**
   连续 3 次同两音交替（A-B-A-B）会触发级进延伸 / 三度跳进 / 短休止，
   而不是让主奏在两个邻近音之间无限 Ping-Pong。

3. **滑动窗口音高丰富度**
   每 2 小节（非纯留白段）至少 4 个不同音高；不足时先改写重复音，
   再在句内空隙补一个短音，保证旋律线条真实起伏。

4. **大跳后的反向级进解决**
   允许五度~八度的表现力跳进；跳进后优先反向 1~2 半音回收，
   仅抑制「连续两次同向极端大跳」，保留包围音、半音趋近与色彩延伸音。

主题动机仍按 A → A' → B → A'' 规划；契约函数签名保持
`generate_lead(params, bars, seed=None)` 兼容（额外 spotlight_bias 为可选参数）。
"""
from __future__ import annotations

import dataclasses
import random
from collections import Counter
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from jazzamb.contracts import MusicalParams, NoteEvent
from jazzamb.engine.harmony import (
    Chord,
    chord_tone_pitches,
    progression_for,
    scale_pitches,
)

LEAD_UNIT = 8.0  # 2 小节一个呼吸单元（拍）

# ---- 规范 2.6：软边界 ----
LEAD_SOFT_LOW = 52       # E3
LEAD_SOFT_HIGH = 88      # E6
LEAD_SPOTLIGHT_HIGH = 91  # G6，仅高光窗口
LEAP_MIN = 5             # 五度及以上视为大跳（半音数）
ABAB_TRANSITIONS = 3     # 三次同两音交替（4 个音、3 次进行）即触发
MIN_DISTINCT_PITCHES = 4

# 段落级音区轮廓：每 2 小节换一个重心，避免整首主奏缩在 10 个半音里。
# 数值是 MIDI 中央音高，具体落点仍由和弦音/音阶软吸附决定。
REGISTER_CONTOUR = (
    62, 67, 60, 72, 65, 76, 62, 69,
    64, 74, 58, 70, 66, 78, 63, 71,
)

# ---- 风格演奏档案 ----
STYLE_PROFILE = {
    "jp_club_jazz": dict(vel=(56, 94), land_pref=(0, 3, 7, 10), micro=0.04),
    "us_swing": dict(vel=(62, 104), land_pref=(0, 3, 4, 7, 10, 11), micro=0.06),
}


@dataclass(frozen=True)
class MotifTheme:
    """可记忆的音程轮廓 + 节奏型。"""
    intervals: Tuple[int, ...]
    rhythm: Tuple[float, ...]
    name: str = ""


# 主题库：每种风格给 4 个「有记忆点」的轮廓
THEME_LIBRARY = {
    "jp_club_jazz": [
        MotifTheme((2, -1, 3, -2), (0.5, 0.5, 0.75, 1.0), "拱形色彩"),
        MotifTheme((3, -2, 2, 1), (0.75, 0.5, 0.5, 1.0), "推进回落"),
        MotifTheme((-2, 3, -1, 2), (0.5, 0.75, 0.5, 1.0), "低起高走"),
        MotifTheme((2, 2, -3, 2), (0.5, 0.25, 0.75, 1.5), "级进跳落"),
    ],
    "us_swing": [
        MotifTheme((3, -2, 2, -1), (0.5, 0.5, 0.5, 1.0), "bebop 跳进"),
        MotifTheme((5, -3, -1, 2), (0.5, 1.0, 0.5, 0.5), "大跳下行"),
        MotifTheme((-4, 2, 1, -2), (0.5, 0.5, 0.5, 1.0), "反向轮廓"),
        MotifTheme((2, -1, 3, -2), (0.75, 0.5, 0.5, 0.75), "摇摆拱形"),
    ],
}


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, float(value)))


def _nearest_pitch(values: Sequence[int], target: int) -> int:
    return min(values, key=lambda p: (abs(p - target), p))


def _pick_theme(style: str, rng: random.Random) -> MotifTheme:
    lib = THEME_LIBRARY.get(style, THEME_LIBRARY["jp_club_jazz"])
    return rng.choice(lib)


def _with_pitch(note: NoteEvent, pitch: int) -> NoteEvent:
    return NoteEvent(
        beat=note.beat,
        pitch=int(pitch),
        duration=note.duration,
        velocity=note.velocity,
        bus=note.bus,
        voice=note.voice,
    )


# --------------------------------------------------------------------------- #
# 软边界：完整八度折叠（绝不硬钳位到边界）
# --------------------------------------------------------------------------- #
def fold_pitch_to_range(pitch: int, high: int = LEAD_SOFT_HIGH) -> int:
    """把越界音按 ±12 完整八度折叠回 [LEAD_SOFT_LOW, high]。

    注意：本函数不使用 min/max 把音高钳到边界。例如 49 -> 61、93 -> 81，
    同一段越界旋律会保留相对轮廓，而不是全部撞成 52 或 88。
    """
    p = int(pitch)
    guard = 0
    while p < LEAD_SOFT_LOW and guard < 16:
        p += 12
        guard += 1
    while p > high and guard < 32:
        p -= 12
        guard += 1
    # 极端输入兜底：仍保持八度等价，不产生边界同音堆叠。
    if p < LEAD_SOFT_LOW:
        p += 12
    if p > high:
        p -= 12
    return int(p)


def _bar_high(bar: int, windows: Sequence[Tuple[int, int]]) -> int:
    return LEAD_SPOTLIGHT_HIGH if _in_spotlight(bar, windows) else LEAD_SOFT_HIGH


def _fold_notes(notes: Sequence[NoteEvent],
                windows: Sequence[Tuple[int, int]]) -> List[NoteEvent]:
    out: List[NoteEvent] = []
    for note in notes:
        high = _bar_high(int(note.beat // 4), windows)
        out.append(_with_pitch(note, fold_pitch_to_range(note.pitch, high)))
    return out


# --------------------------------------------------------------------------- #
# 主题渲染（含变奏 / 戏剧化留白 / 微时序）
# --------------------------------------------------------------------------- #
def _render_theme(
    theme: MotifTheme,
    style: str,
    scale: Sequence[int],
    chord: Chord,
    start_beat: float,
    unit_beats: float,
    rng: random.Random,
    prev_pitch: Optional[int],
    mode: str = "theme",     # theme | transpose | invert | rhythmic
    drama: bool = False,
    airiness: float = 0.5,
    high: int = LEAD_SOFT_HIGH,
    register_hint: Optional[int] = None,
) -> List[NoteEvent]:
    prof = STYLE_PROFILE.get(style, STYLE_PROFILE["jp_club_jazz"])
    scale = [p for p in scale if LEAD_SOFT_LOW <= p <= high]
    if not scale:
        scale = scale_pitches(style, LEAD_SOFT_LOW, high)
    chord_tones = chord_tone_pitches(chord, LEAD_SOFT_LOW, high) or list(scale)
    pool = sorted(set(scale) | set(chord_tones))

    if register_hint is not None:
        # 向段落音区重心靠近，但每句最多移动 7 个半音，保留可唱的连贯性。
        target = int(register_hint)
        if prev_pitch is not None:
            target = prev_pitch + max(-7, min(7, target - prev_pitch))
        anchor = _nearest_pitch(chord_tones, target)
    elif prev_pitch is not None:
        anchor = _nearest_pitch(chord_tones, prev_pitch)
    else:
        mid = [p for p in chord_tones if 58 <= p <= 78] or chord_tones
        anchor = rng.choice(mid)
    anchor = fold_pitch_to_range(anchor, high)

    intervals = list(theme.intervals)
    rhythm = list(theme.rhythm)
    # 留白越高，主题只呈现前几音（保持可识别轮廓，但更稀疏）
    if airiness >= 0.75:
        n = min(3, len(intervals))
        intervals, rhythm = intervals[:n], rhythm[:n]
    elif airiness >= 0.55:
        n = min(4, len(intervals))
        intervals, rhythm = intervals[:n], rhythm[:n]
    if mode == "invert":
        intervals = [-i for i in intervals]
    elif mode == "rhythmic":
        rhythm = [max(0.25, r * 0.5) for r in rhythm]
    elif mode == "transpose":
        anchor = fold_pitch_to_range(anchor + rng.choice([-2, 2, 5]), high)

    current = anchor
    notes: List[NoteEvent] = []
    beat = start_beat
    used = 0.0
    for i, iv in enumerate(intervals):
        if i > 0:
            step = iv
            if mode == "rhythmic" and rng.random() < 0.25:
                step = int(step * 0.5) or (1 if step > 0 else -1)
            # 用半音轮廓驱动，再贴回音阶/和弦池；越界时完整八度折返。
            current = _nearest_pitch(pool, fold_pitch_to_range(current + step, high))
        if i == 0 or i == len(intervals) - 1:
            current = _nearest_pitch(chord_tones, current)
            current = fold_pitch_to_range(current, high)
        dur = rhythm[i % len(rhythm)]
        if used + dur > unit_beats * 0.85 and len(notes) >= 1:
            break
        # 微时序：jp 微抢拍/滞后，us 摇摆延迟（不破坏节拍网格感）
        micro = rng.uniform(-prof["micro"], prof["micro"])
        vel = rng.randint(*prof["vel"])
        notes.append(NoteEvent(beat=round(max(0.0, beat + micro), 4),
                               pitch=int(current), duration=round(dur, 4),
                               velocity=int(vel), bus="lead", voice="lead"))
        beat += dur
        used += dur

    # 戏剧化留白：最高点之后突然抽空 1~3 拍，再让后续音符切入
    if drama and len(notes) >= 3:
        peak_i = max(range(len(notes)), key=lambda k: notes[k].pitch)
        if peak_i < len(notes) - 1 and rng.random() < 0.55:
            rest = rng.uniform(1.0, min(3.0, unit_beats * 0.35))
            for n in notes[peak_i + 1:]:
                n.beat = round(n.beat + rest, 4)
    return notes


def _make_landing_at(rng: random.Random, style: str, chord: Chord,
                     scale: Sequence[int], prev_pitch: int,
                     beat: float, max_dur: float,
                     high: int = LEAD_SOFT_HIGH) -> NoteEvent:
    prof = STYLE_PROFILE.get(style, STYLE_PROFILE["jp_club_jazz"])
    chord_tones = chord_tone_pitches(chord, LEAD_SOFT_LOW, high) or list(scale)
    prefs = [p for p in chord_tones if (p - chord.root) % 12 in prof["land_pref"]]
    pool = [p for p in (prefs or chord_tones) if 52 <= p <= 84] or (prefs or chord_tones)
    target = _nearest_pitch(pool, prev_pitch)
    target = fold_pitch_to_range(target, high)
    dur = max(0.75, min(max_dur, rng.uniform(1.4, 2.4)))
    return NoteEvent(beat=round(beat, 4), pitch=int(target), duration=round(dur, 4),
                     velocity=int(rng.randint(74, 96)), bus="lead", voice="lead")


# --------------------------------------------------------------------------- #
# 乐句
# --------------------------------------------------------------------------- #
def _make_breath_phrase(theme: MotifTheme, params: MusicalParams, chords: Sequence[Chord],
                        start_beat: float, unit_beats: float,
                        rng: random.Random, prev_pitch: Optional[int],
                        mode: str = "theme", drama: bool = True,
                        high: int = LEAD_SOFT_HIGH,
                        register_hint: Optional[int] = None) -> List[NoteEvent]:
    style = params.style
    airiness = _clamp(params.airiness)
    scale = scale_pitches(style, LEAD_SOFT_LOW, high)
    chord = chords[min(len(chords) - 1, int(start_beat // 4))]
    # 留白越高走句越短；低留白时覆盖大半单元（热闹场景更满）
    if airiness >= 0.55:
        line_beats = unit_beats * 0.5
    elif airiness >= 0.40:
        line_beats = unit_beats * 0.65
    else:
        line_beats = unit_beats * 0.8
    line = _render_theme(theme, style, scale, chord, start_beat, line_beats,
                         rng, prev_pitch, mode=mode, drama=drama,
                         airiness=params.airiness, high=high,
                         register_hint=register_hint)
    notes = list(line)
    # 低留白（热闹场景）：主题再变奏一次，把走句填满（更多声部互动感）
    if airiness < 0.40 and line:
        var = _render_theme(theme, style, scale, chord,
                            start_beat + line_beats * 0.45, line_beats * 0.4,
                            rng, line[-1].pitch, mode="transpose", drama=False,
                            airiness=0.2, high=high,
                            register_hint=(register_hint + 2) if register_hint is not None else None)
        notes.extend(var)
        line = notes
    if line:
        notes.append(_make_landing_at(rng, style, chord, scale, line[-1].pitch,
                                      start_beat + line_beats - 0.5, 1.2, high=high))
    return notes


def _make_spotlight_phrase(theme: MotifTheme, params: MusicalParams, chords: Sequence[Chord],
                           start_beat: float, unit_beats: float,
                           rng: random.Random, prev_pitch: Optional[int],
                           register_hint: Optional[int] = None) -> List[NoteEvent]:
    """高光：主题完整呈现 + 变奏呼应（前后两半），强落点；音域上限 91。"""
    style = params.style
    high = LEAD_SPOTLIGHT_HIGH
    scale = scale_pitches(style, LEAD_SOFT_LOW, high)
    chord = chords[min(len(chords) - 1, int(start_beat // 4))]

    line = _render_theme(theme, style, scale, chord, start_beat, unit_beats * 0.45,
                         rng, prev_pitch, mode="theme", drama=False, airiness=0.2,
                         high=high, register_hint=register_hint)
    notes = list(line)
    # 高留白场景的高光也保持克制：只留主题前半 + 强落点，不堆满双半句。
    if line and params.airiness < 0.58:
        var = _render_theme(theme, style, scale, chord, start_beat + unit_beats * 0.45,
                            unit_beats * 0.4, rng, line[-1].pitch, mode="transpose",
                            drama=False, airiness=0.2, high=high,
                            register_hint=(register_hint + 3) if register_hint is not None else None)
        notes.extend(var)
    if notes:
        notes.append(_make_landing_at(rng, style, chord, scale, notes[-1].pitch,
                                      start_beat + unit_beats * 0.82, unit_beats * 0.18,
                                      high=high))
    return notes


# --------------------------------------------------------------------------- #
# 高光窗口
# --------------------------------------------------------------------------- #
def plan_spotlights(bars: int, energy: float, tension: float,
                    rng: random.Random, forced: bool = False,
                    bias: float = 0.0) -> List[Tuple[int, int]]:
    prob = min(0.95, 0.30 + 0.50 * _clamp(energy) + 0.35 * _clamp(tension) + float(bias))
    windows: List[Tuple[int, int]] = []
    bar = rng.randint(0, 3)
    while bar < bars:
        gap = rng.randint(8, 16)
        if (forced or rng.random() < prob) and bar + 2 <= bars:
            dur = rng.randint(2, 4)
            windows.append((bar, min(bars, bar + dur)))
            bar += dur + gap
        else:
            bar += gap
    return windows


def _in_spotlight(bar: int, windows: Sequence[Tuple[int, int]]) -> bool:
    return any(s <= bar < e for s, e in windows)


def spotlight_windows(bars: int, params: MusicalParams, seed: Optional[int] = None,
                      bias: float = 0.0) -> List[Tuple[int, int]]:
    rng = random.Random(seed) if seed is not None else random.Random()
    energy = _clamp((float(params.density) - 0.20) / 0.60)
    return plan_spotlights(bars, energy, params.tension, rng, bias=bias)


# --------------------------------------------------------------------------- #
# 旋律艺术化护栏（规范 2.6）
# --------------------------------------------------------------------------- #
def _pool_for_bar(style: str, chord: Chord, high: int) -> List[int]:
    return sorted(set(scale_pitches(style, LEAD_SOFT_LOW, high))
                  | set(chord_tone_pitches(chord, LEAD_SOFT_LOW, high)))


def _snap_to_pool(target: int, pool: Sequence[int], high: int,
                  avoid: Optional[Sequence[int]] = None) -> int:
    avoid_set = set(int(x) for x in (avoid or ()))
    target = fold_pitch_to_range(target, high)
    for p in sorted(pool, key=lambda x: (abs(x - target), x)):
        if p not in avoid_set:
            return int(p)
    return int(target)


def _shape_leaps(notes: Sequence[NoteEvent], params: MusicalParams,
                 chords: Sequence[Chord],
                 windows: Sequence[Tuple[int, int]]) -> List[NoteEvent]:
    """大跳后反向级进解决；仅抑制连续两次同向极端大跳。"""
    if len(notes) < 2:
        return list(notes)
    out = list(notes)
    # jp 的线条更讲究「大跳必有回收」；us_swing 保留 bebop 的连续跳进语汇，
    # 只禁止连续两次同向极端大跳，避免两种风格被同一把尺子磨平。
    strict_resolution = params.style != "us_swing"
    prev = out[0].pitch
    prev_leap = 0
    for i in range(1, len(out)):
        note = out[i]
        cur = note.pitch
        leap = cur - prev
        high = _bar_high(int(note.beat // 4), windows)
        chord = chords[min(len(chords) - 1, int(note.beat // 4))]
        pool = _pool_for_bar(params.style, chord, high)
        target = cur

        # 极端超过八度的跳进先折成等音程的八度，不做无意义的十九度乱跳。
        if abs(leap) > 12:
            target = prev + (12 if leap > 0 else -12)
        elif abs(prev_leap) >= LEAP_MIN:
            same_dir = (leap * prev_leap) > 0
            if same_dir and abs(leap) >= LEAP_MIN:
                # 连续两次同向大跳：强制反向级进回收。
                target = prev - (2 if prev_leap > 0 else -2)
            elif strict_resolution and not (leap * prev_leap < 0 and 1 <= abs(leap) <= 2):
                # jp：大跳之后优先反向 1~2 半音解决，保留日系线条的呼吸感。
                target = prev - (2 if prev_leap > 0 else -2)

        if target != cur:
            cur = _snap_to_pool(target, pool, high, avoid=(prev,))
            out[i] = _with_pitch(note, cur)

        prev_leap = cur - prev
        prev = cur
    return out


def _break_pingpong(notes: Sequence[NoteEvent], params: MusicalParams,
                    chords: Sequence[Chord], windows: Sequence[Tuple[int, int]]) -> List[NoteEvent]:
    """检测并打断 A-B-A-B 两音循环：级进延伸 / 三度跳进 / 短休止。"""
    out = list(notes)
    for _ in range(64):
        changed = False
        for i in range(3, len(out)):
            a, b, c, d = out[i - 3].pitch, out[i - 2].pitch, out[i - 1].pitch, out[i].pitch
            if not (d == b and c == a and d != c):
                continue
            note = out[i]
            high = _bar_high(int(note.beat // 4), windows)
            chord = chords[min(len(chords) - 1, int(note.beat // 4))]
            pool = _pool_for_bar(params.style, chord, high)
            replaced = False
            # 优先级进延伸，其次三度/四度/五度，最后半音或反向小跳。
            for offset in (2, -2, 3, -3, 4, -4, 1, -1, 5, -5):
                target = _snap_to_pool(c + offset, pool, high, avoid=(c, d))
                if target != c and target != d:
                    out[i] = _with_pitch(note, target)
                    replaced = True
                    break
            if not replaced:
                # 无合适音高时用短休止打断循环。
                del out[i]
            changed = True
            break
        if not changed:
            break
    return out


def _diversity_target(block_notes: Sequence[NoteEvent], style: str,
                      chords: Sequence[Chord], start_bar: int, end_bar: int,
                      anchor: int, used: set) -> Optional[int]:
    high = LEAD_SPOTLIGHT_HIGH if any(n.pitch > LEAD_SOFT_HIGH for n in block_notes) else LEAD_SOFT_HIGH
    pool: set = set()
    for bar in range(start_bar, min(end_bar, len(chords))):
        pool |= set(chord_tone_pitches(chords[bar], LEAD_SOFT_LOW, high))
    pool |= set(scale_pitches(style, LEAD_SOFT_LOW, high))
    candidates = [p for p in pool if p not in used]
    if not candidates:
        return None
    return int(min(candidates, key=lambda p: (abs(p - anchor), p)))


def _find_free_slot(block_notes: Sequence[NoteEvent], start: float, end: float) -> Optional[float]:
    """在乐句内部找不重叠的短音落点，优先贴着已有音符以保持动机分组。"""
    ordered = sorted(block_notes, key=lambda n: (n.beat, n.pitch))
    for note in ordered:
        candidate = note.beat + note.duration + 0.25
        if candidate + 0.12 <= end and _is_free(candidate, block_notes):
            return round(candidate, 4)
    step = 0.25
    pos = start + step
    while pos + 0.12 <= end:
        if _is_free(pos, block_notes):
            return round(pos, 4)
        pos += step
    return None


def _is_free(beat: float, notes: Sequence[NoteEvent]) -> bool:
    for note in notes:
        if note.beat - 0.01 <= beat < note.beat + note.duration - 0.01:
            return False
        if abs(note.beat - beat) < 0.12:
            return False
    return True


def _ensure_diversity(notes: Sequence[NoteEvent], bars: int, params: MusicalParams,
                      chords: Sequence[Chord],
                      windows: Sequence[Tuple[int, int]]) -> List[NoteEvent]:
    """每 2 小节（滑动窗口，非纯留白段）至少 4 个不同音高。

    逐小节滑动检查 bars 个窗口（1-2、2-3、…），先改写窗口内重复音；
    只有当窗口本身不足 4 个音符时才在句内空隙补短音，尽量不破坏留白。
    """
    result = sorted(notes, key=lambda n: (n.beat, n.pitch))
    for _ in range(max(8, bars * 2)):
        changed = False
        for bar in range(max(0, bars - 1)):
            start = bar * 4.0
            end = min(bars * 4.0, start + 8.0)
            block_notes = [n for n in result if start <= n.beat < end]
            if not block_notes:
                continue  # 纯留白段不强制
            used = {n.pitch for n in block_notes}
            if len(used) >= MIN_DISTINCT_PITCHES:
                continue

            # 1) 先改写重复音（不增加音符、不破坏留白）。
            freq = Counter(n.pitch for n in block_notes)
            duplicate_pitches = [p for p, c in freq.items() if c > 1]
            replaced = False
            if duplicate_pitches:
                duplicate_pitches.sort(key=lambda p: (-freq[p], p))
                for pitch in duplicate_pitches:
                    indexes = [i for i, n in enumerate(result)
                               if start <= n.beat < end and n.pitch == pitch]
                    for idx in reversed(indexes[1:]):
                        anchor = result[idx].pitch
                        target = _diversity_target(block_notes, params.style, chords,
                                                   int(start // 4), int(end // 4),
                                                   anchor, used)
                        if target is None:
                            continue
                        result[idx] = _with_pitch(result[idx], target)
                        replaced = True
                        changed = True
                        break
                    if replaced:
                        break
            if replaced:
                result.sort(key=lambda n: (n.beat, n.pitch))
                continue

            # 2) 音符本身不足 4 个时，在句内空隙补短音（不是整段填满）。
            if len(block_notes) >= MIN_DISTINCT_PITCHES:
                continue
            anchor = int(sum(n.pitch for n in block_notes) / len(block_notes))
            target = _diversity_target(block_notes, params.style, chords,
                                       int(start // 4), int(end // 4), anchor, used)
            slot = _find_free_slot(block_notes, start, end)
            if target is None or slot is None:
                continue
            high = _bar_high(int(slot // 4), windows)
            result.append(NoteEvent(beat=slot, pitch=fold_pitch_to_range(target, high),
                                    duration=0.25, velocity=62, bus="lead", voice="lead"))
            result.sort(key=lambda n: (n.beat, n.pitch))
            changed = True
        if not changed:
            break
    return result


def _abab_count(notes: Sequence[NoteEvent]) -> int:
    """统计四音窗口里 A-B-A-B 的次数（连续三次同两音交替）。"""
    pitches = [n.pitch for n in sorted(notes, key=lambda x: (x.beat, x.pitch))]
    count = 0
    for i in range(len(pitches) - 3):
        a, b, c, d = pitches[i:i + 4]
        if a == c and b == d and a != b:
            count += 1
    return count


def _diversity_counts(notes: Sequence[NoteEvent], bars: int) -> List[Tuple[int, int, int]]:
    """返回每个 2 小节窗口的 (起始小节, 音符数, 不同音高数)。"""
    rows: List[Tuple[int, int, int]] = []
    for block in range((bars + 1) // 2):
        start = block * 8.0
        end = min(bars * 4.0, start + 8.0)
        seg = [n for n in notes if start <= n.beat < end]
        rows.append((block * 2 + 1, len(seg), len({n.pitch for n in seg})))
    return rows


def _constraints_ok(notes: Sequence[NoteEvent], bars: int,
                    windows: Sequence[Tuple[int, int]]) -> bool:
    if not notes:
        return True
    for note in notes:
        high = _bar_high(int(note.beat // 4), windows)
        if note.pitch < LEAD_SOFT_LOW or note.pitch > high:
            return False
    if _abab_count(notes) != 0:
        return False
    for _, count, distinct in _diversity_counts(notes, bars):
        if count > 0 and distinct < MIN_DISTINCT_PITCHES:
            return False
    pitches = [n.pitch for n in sorted(notes, key=lambda x: (x.beat, x.pitch))]
    if any(abs(pitches[i + 1] - pitches[i]) > 12 for i in range(len(pitches) - 1)):
        return False
    return True


def _dedupe_onsets(notes: Sequence[NoteEvent]) -> List[NoteEvent]:
    """同一拍位只保留最高旋律音，避免重叠变奏产生伪复调。"""
    chosen: Dict[float, NoteEvent] = {}
    for note in sorted(notes, key=lambda n: (n.beat, -n.pitch)):
        key = round(note.beat, 4)
        if key not in chosen:
            chosen[key] = note
    return sorted(chosen.values(), key=lambda n: (n.beat, n.pitch))


def _polish_melody(notes: Sequence[NoteEvent], bars: int, params: MusicalParams,
                   chords: Sequence[Chord],
                   windows: Sequence[Tuple[int, int]]) -> List[NoteEvent]:
    """主奏后处理：软边界 -> 大跳解决 -> 反 Ping-Pong -> 音高丰富度。"""
    current = _dedupe_onsets(notes)
    for _ in range(6):
        current = _fold_notes(current, windows)
        current = _shape_leaps(current, params, chords, windows)
        current = _break_pingpong(current, params, chords, windows)
        current = _ensure_diversity(current, bars, params, chords, windows)
        current = _fold_notes(current, windows)
        current.sort(key=lambda n: (n.beat, n.pitch))
        if _constraints_ok(current, bars, windows):
            break
    # 音高丰富度补音可能跨窗口形成新的 A-B-A-B；最后再做一次全局收敛。
    current = _break_pingpong(current, params, chords, windows)
    current = _ensure_diversity(current, bars, params, chords, windows)
    current = _break_pingpong(current, params, chords, windows)
    current = _fold_notes(current, windows)
    current.sort(key=lambda n: (n.beat, n.pitch))
    return current


# --------------------------------------------------------------------------- #
# 契约函数
# --------------------------------------------------------------------------- #
def generate_lead(params: MusicalParams, bars: int, seed: Optional[int] = None,
                  spotlight_bias: float = 0.0) -> List[NoteEvent]:
    """生成带主题动机、戏剧留白、高光窗口与艺术化护栏的 lead 事件流。"""
    if bars <= 0:
        return []

    total_beats = bars * 4.0
    rng = random.Random(seed) if seed is not None else random.Random()
    chords = progression_for(params.style, bars)
    energy = _clamp((float(params.density) - 0.20) / 0.60)

    windows = plan_spotlights(bars, energy, params.tension, rng, bias=spotlight_bias)

    # 外部事件：airiness 偏移 + 主动高光
    eff_airiness = params.airiness
    try:
        from jazzamb.mood.events import current_event_offsets
        off = current_event_offsets()
        eff_airiness = _clamp(params.airiness + off.get("airiness", 0.0))
        if off.get("spotlight", 0.0) > 0.30 and bars >= 2:
            windows.append((0, min(bars, rng.randint(2, 4))))
    except Exception:
        pass
    p_eff = dataclasses.replace(params, airiness=eff_airiness) if abs(eff_airiness - params.airiness) > 1e-9 else params

    # 主题记忆：A / B 两个主题，乐句按 A → A' → B → A'' 规划
    theme_a = _pick_theme(params.style, rng)
    theme_b = _pick_theme(params.style, rng)
    plan = ("A", "A'", "B", "A''")

    notes: List[NoteEvent] = []
    start = 0.0
    prev_pitch: Optional[int] = None
    unit_idx = 0
    while start < total_beats - 1e-9:
        unit = min(LEAD_UNIT, total_beats - start)
        bar = int(start // 4)
        pname = plan[unit_idx % len(plan)]

        # 整段呼吸：airiness 决定跳过整个单元（不是每句都机械留白）
        rest_unit = False
        if p_eff.airiness >= 0.70:
            rest_unit = (unit_idx % 2 == 1)
        elif p_eff.airiness >= 0.62:
            rest_unit = (unit_idx % 3 == 2)
        if rest_unit:
            start += LEAD_UNIT
            unit_idx += 1
            continue

        high = _bar_high(bar, windows)
        register_hint = REGISTER_CONTOUR[unit_idx % len(REGISTER_CONTOUR)]
        if _in_spotlight(bar, windows):
            phr = _make_spotlight_phrase(theme_a, p_eff, chords, start, unit, rng, prev_pitch,
                                         register_hint=register_hint)
        elif pname == "A":
            phr = _make_breath_phrase(theme_a, p_eff, chords, start, unit, rng, prev_pitch,
                                      mode="theme", drama=True, high=high,
                                      register_hint=register_hint)
        elif pname == "A'":
            phr = _make_breath_phrase(theme_a, p_eff, chords, start, unit, rng, prev_pitch,
                                      mode=rng.choice(("transpose", "invert")),
                                      drama=False, high=high,
                                      register_hint=register_hint)
        elif pname == "B":
            phr = _make_breath_phrase(theme_b, p_eff, chords, start, unit, rng, prev_pitch,
                                      mode="theme", drama=True, high=high,
                                      register_hint=register_hint)
        else:  # A''
            phr = _make_breath_phrase(theme_a, p_eff, chords, start, unit, rng, prev_pitch,
                                      mode="rhythmic", drama=False, high=high,
                                      register_hint=register_hint)

        if phr:
            notes.extend(phr)
            prev_pitch = phr[-1].pitch
        start += LEAD_UNIT
        unit_idx += 1

    notes = _polish_melody(notes, bars, p_eff, chords, windows)
    notes.sort(key=lambda n: (n.beat, n.pitch))
    return notes


def lead_density(notes: Sequence[NoteEvent], bars: int) -> float:
    if bars <= 0:
        return 0.0
    return len(notes) / (bars * 4.0)


def coverage_ratio(notes: Sequence[NoteEvent], bars: int) -> float:
    """lead 音符时值并集覆盖的拍数 / 总拍数。"""
    total = bars * 4.0
    if total <= 0:
        return 0.0
    intervals = sorted((n.beat, n.beat + n.duration) for n in notes)
    covered = 0.0
    cur_start = cur_end = None
    for s, e in intervals:
        if e <= s:
            continue
        if cur_start is None:
            cur_start, cur_end = s, e
        elif s <= cur_end + 1e-9:
            cur_end = max(cur_end, e)
        else:
            covered += cur_end - cur_start
            cur_start, cur_end = s, e
    if cur_start is not None:
        covered += cur_end - cur_start
    return covered / total
