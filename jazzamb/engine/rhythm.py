# -*- coding: utf-8 -*-
"""节奏与和声常驻层：鼓 + 贝斯 + comp + pad。

这一层完全不依赖 lead：即使 generate_lead 返回空列表，
鼓组、贝斯与和声仍会按拍网格完整推进，是房间里的“律动底座”。

两种风格：
  jp_club_jazz —— four-on-the-floor / bossa / half-time 三档鼓型（按 energy 选），
                  贝斯根音+五度+主音 pedal，电钢 3/7 音 comp，宽 Pad 铺底；
  us_swing     —— swing ride + 三连音摇摆 + Walking Bass + 切分 comp。
"""
from __future__ import annotations

from typing import List, Tuple

from jazzamb.contracts import MusicalParams, NoteEvent
from jazzamb.engine.harmony import (
    Chord,
    bass_pitch,
    comp_voicing,
    pad_voicing,
    progression_for,
)

# ---- GM 鼓音色 ----
KICK = 36
SNARE = 38
RIM = 37
CLAP = 39
CLOSED_HAT = 42
PEDAL_HAT = 44
OPEN_HAT = 46
RIDE = 51
SHAKER = 70

# us_swing 的摇摆八分音符落点：每拍后半拍放在 2/3 处（三连音的感觉）
SWING_OFFBEAT = 2.0 / 3.0


def _add(
    events: List[NoteEvent],
    beat: float,
    pitch: int,
    duration: float,
    velocity: int,
    bus: str,
    voice: str,
    total_beats: float,
) -> None:
    """统一入口：裁剪时值、丢弃越界事件，保证片段内事件干净。"""
    if beat < 0 or beat >= total_beats:
        return
    dur = max(0.05, min(float(duration), total_beats - beat))
    events.append(
        NoteEvent(
            beat=round(float(beat), 4),
            pitch=int(pitch),
            duration=round(dur, 4),
            velocity=int(max(1, min(127, velocity))),
            bus=bus,
            voice=voice,
        )
    )


# --------------------------------------------------------------------------- #
# 鼓组
# --------------------------------------------------------------------------- #
def _jp_drum_pattern(
    events: List[NoteEvent], bar: int, energy: float, total_beats: float
) -> str:
    """jp 鼓型：按 energy 选 half-time / bossa / four-on-the-floor。"""
    start = bar * 4.0
    if energy < 0.35:
        pattern = "half-time"
        # 半拍感：底鼓 1，军鼓 3，踩镲每拍
        _add(events, start + 0, KICK, 0.5, 102, "rhythm", "drums", total_beats)
        _add(events, start + 2, SNARE, 0.5, 82, "rhythm", "drums", total_beats)
        for b in range(4):
            vel = 64 if b % 2 == 0 else 52
            _add(events, start + b, CLOSED_HAT, 0.25, vel, "rhythm", "drums", total_beats)
        _add(events, start + 3.5, OPEN_HAT, 0.5, 46, "rhythm", "drums", total_beats)
    elif energy < 0.65:
        pattern = "bossa"
        # Bossa：底鼓 1、2.5；rim 敲 3-2 clave；shaker 16 分连续
        _add(events, start + 0, KICK, 0.5, 92, "rhythm", "drums", total_beats)
        _add(events, start + 2.5, KICK, 0.5, 84, "rhythm", "drums", total_beats)
        for off in (0.5, 1.5, 3.0):
            _add(events, start + off, RIM, 0.25, 76, "rhythm", "drums", total_beats)
        for b in range(4):
            _add(events, start + b, CLOSED_HAT, 0.2, 58, "rhythm", "drums", total_beats)
        for i in range(16):
            vel = 42 if i % 2 == 0 else 30
            _add(events, start + i * 0.25, SHAKER, 0.12, vel, "rhythm", "drums", total_beats)
    else:
        pattern = "four-on-the-floor"
        # 四踩：底鼓每拍，拍手 2/4，八分踩镲
        for b in range(4):
            _add(events, start + b, KICK, 0.25, 108, "rhythm", "drums", total_beats)
        for off in (1, 3):
            _add(events, start + off, CLAP, 0.25, 96, "rhythm", "drums", total_beats)
        for i in range(8):
            beat = start + i * 0.5
            if abs((beat - start) - 3.5) < 1e-9:
                _add(events, beat, OPEN_HAT, 0.4, 58, "rhythm", "drums", total_beats)
            else:
                vel = 68 if i % 2 == 0 else 44
                _add(events, beat, CLOSED_HAT, 0.2, vel, "rhythm", "drums", total_beats)
        for b in range(4):
            _add(events, start + b, RIDE, 0.25, 48, "rhythm", "drums", total_beats)
    return pattern


def _us_drum_pattern(
    events: List[NoteEvent], bar: int, total_beats: float
) -> None:
    """us_swing 鼓型：swing ride 每拍 + 三连音后半拍，脚踩镲 2/4。"""
    start = bar * 4.0
    for b in range(4):
        # 每拍的正拍 ride：重音
        _add(events, start + b, RIDE, 0.22, 94 if b in (0, 2) else 82, "rhythm", "drums", total_beats)
        # 三连音摇摆的“哒”：2/3 拍处
        _add(events, start + b + SWING_OFFBEAT, RIDE, 0.18, 66, "rhythm", "drums", total_beats)
    for b in (1, 3):
        _add(events, start + b, PEDAL_HAT, 0.2, 60, "rhythm", "drums", total_beats)
        _add(events, start + b, SNARE, 0.22, 86, "rhythm", "drums", total_beats)
    for b in range(4):
        # 轻踩底鼓（feathered bass drum），保持摇摆脉冲
        _add(events, start + b, KICK, 0.18, 38, "rhythm", "drums", total_beats)


# --------------------------------------------------------------------------- #
# 贝斯
# --------------------------------------------------------------------------- #
def _jp_bass(
    events: List[NoteEvent], bar: int, chord: Chord, pattern: str, total_beats: float
) -> None:
    """jp：根音 + 五度 + 主音 pedal 持续。"""
    start = bar * 4.0
    root = bass_pitch(chord, 2)
    fifth = root + 7

    # 主音 pedal：低频长音铺满整小节，音量很低，只提供“地面感”
    tonic_pc = 9  # A 小调主音
    pedal = 12 * 2 + tonic_pc  # A1 = 33
    _add(events, start, pedal, 4.0, 42, "rhythm", "bass", total_beats)

    if pattern == "half-time":
        _add(events, start + 0, root, 2.0, 88, "rhythm", "bass", total_beats)
        _add(events, start + 2.5, fifth, 1.0, 72, "rhythm", "bass", total_beats)
    elif pattern == "bossa":
        _add(events, start + 0, root, 1.5, 92, "rhythm", "bass", total_beats)
        _add(events, start + 2.0, fifth, 1.0, 78, "rhythm", "bass", total_beats)
        _add(events, start + 3.5, root + 12, 0.5, 68, "rhythm", "bass", total_beats)
    else:
        _add(events, start + 0, root, 1.5, 96, "rhythm", "bass", total_beats)
        _add(events, start + 2.0, fifth, 0.75, 80, "rhythm", "bass", total_beats)
        _add(events, start + 3.5, root + 12, 0.5, 72, "rhythm", "bass", total_beats)


def _nearest_pitch(pitch_class: int, center: int, low: int = 33, high: int = 55) -> int:
    """把 pitch class 放到 center 附近、[low, high] 内最接近的音高。"""
    candidates = [p for p in range(low, high + 1) if p % 12 == pitch_class % 12]
    if not candidates:
        return center
    return min(candidates, key=lambda p: (abs(p - center), p))


def _us_walking_bass(
    events: List[NoteEvent],
    bar: int,
    chord: Chord,
    next_chord: Chord,
    total_beats: float,
) -> None:
    """us：四分音符 Walking Bass —— 根音、三/五度、半音经过音走向下一小节根音。"""
    start = bar * 4.0
    root = bass_pitch(chord, 2)
    pcs = [chord.root + iv for iv in chord.intervals]
    third_pc = next((p for p in pcs if (p - chord.root) % 12 in (3, 4)), chord.root + 4)
    fifth_pc = chord.root + 7
    seventh_pc = next((p for p in pcs if (p - chord.root) % 12 in (10, 11)), chord.root + 10)

    third = _nearest_pitch(third_pc, root + 5)
    fifth = _nearest_pitch(fifth_pc, root + 7)
    seventh = _nearest_pitch(seventh_pc, root + 3)
    next_root = _nearest_pitch(next_chord.root, root)

    # 半音靠近下一小节根音：制造 walking 的推进感
    approach = next_root - 1 if next_root - 1 >= 33 else next_root + 1

    line: Tuple[Tuple[float, int, int], ...] = (
        (0.0, root, 98),
        (1.0, third, 82),
        (2.0, fifth if bar % 2 == 0 else seventh, 88),
        (3.0, approach, 76),
    )
    for offset, pitch, vel in line:
        _add(events, start + offset, pitch, 0.95, vel, "rhythm", "bass", total_beats)


# --------------------------------------------------------------------------- #
# 电钢 comp
# --------------------------------------------------------------------------- #
def _jp_comp(
    events: List[NoteEvent], bar: int, chord: Chord, pattern: str, energy: float, total_beats: float
) -> None:
    """jp：电钢 3/7 音 + 延伸音，按鼓型给不同的切分。"""
    start = bar * 4.0
    voicing = comp_voicing(chord)
    if pattern == "half-time":
        hits = ((0.0, 1.75), (2.5, 0.75))
    elif pattern == "bossa":
        hits = ((0.5, 0.75), (1.5, 0.5), (2.5, 0.75))
    else:
        hits = ((0.5, 0.35), (1.5, 0.35), (2.5, 0.35), (3.5, 0.35))

    base_vel = 60 + int(20 * energy)
    for offset, dur in hits:
        for i, pitch in enumerate(voicing):
            vel = base_vel - i * 4
            _add(events, start + offset, pitch, dur, vel, "harmony", "comp", total_beats)


def _us_comp(events: List[NoteEvent], bar: int, chord: Chord, total_beats: float) -> None:
    """us：swing 切分 comp（Charleston 味道），全部落在三连音摇摆网格上。"""
    start = bar * 4.0
    voicing = comp_voicing(chord)
    if bar % 2 == 0:
        hits = ((0.0, 0.8), (1.0 + SWING_OFFBEAT, 0.5), (2.0 + SWING_OFFBEAT, 0.75))
    else:
        hits = ((SWING_OFFBEAT, 0.5), (1.0, 0.75), (3.0, 0.5))
    for offset, dur in hits:
        for i, pitch in enumerate(voicing):
            _add(events, start + offset, pitch, dur, 74 - i * 5, "harmony", "comp", total_beats)


# --------------------------------------------------------------------------- #
# Pad
# --------------------------------------------------------------------------- #
def _jp_pad(events: List[NoteEvent], bar: int, chord: Chord, warmth: float, total_beats: float) -> None:
    """jp：宽合成 Pad 长音铺底，每小节一个和弦。"""
    start = bar * 4.0
    voicing = pad_voicing(chord)
    vel = 34 + int(12 * warmth)
    for i, pitch in enumerate(voicing):
        _add(events, start, pitch, 4.0, vel - min(i, 3), "harmony", "pad", total_beats)


# --------------------------------------------------------------------------- #
# 契约函数
# --------------------------------------------------------------------------- #
def _improv_fill(events: List[NoteEvent], bar: int, total_beats: float) -> None:
    """节奏发挥：小节末尾 16 分军鼓/通鼓 fill（VARIATION_IMPROV 用）。"""
    start = bar * 4.0
    for i in range(4):
        beat = start + 3.5 + i * 0.125
        pitch = SNARE if i % 2 == 0 else 47  # 军鼓 / 低通鼓
        _add(events, beat, pitch, 0.1, 72 + i * 8, "rhythm", "drums", total_beats)


def _apply_density_envelope(events: List[NoteEvent], scale: float) -> List[NoteEvent]:
    """节奏收放：低密度时做减法（去 hats/shaker/弱音/短经过音），保留骨架。"""
    out: List[NoteEvent] = []
    for e in events:
        if e.voice == "drums":
            if scale < 0.45 and e.pitch in (42, 44, 46, 70):   # hats / shaker
                continue
            if scale < 0.65 and e.velocity < 60:                # ghost notes
                continue
        elif e.voice == "bass":
            if scale < 0.50 and e.duration < 0.9:               # 短经过音
                continue
        elif e.voice == "comp":
            if scale < 0.40 and e.duration < 0.5:
                continue
        out.append(e)
    return out


def generate_rhythm_harmony(params: MusicalParams, bars: int,
                            improv: bool = False,
                            density_scale: float = 1.0) -> List[NoteEvent]:
    """生成鼓/贝斯/comp/pad 事件流；不读取、不依赖任何 lead 状态。

    Args:
        params: 映射层输出的音乐参数。
        bars: 生成的小节数（4/4 拍，每小节 4 拍）。
        improv: 是否加入节奏发挥（VARIATION_IMPROV 段的小节末 fill）。
    Returns:
        按 beat 升序排列的 NoteEvent 列表。
    """
    if bars <= 0:
        return []

    total_beats = bars * 4.0
    events: List[NoteEvent] = []
    chords = progression_for(params.style, bars)
    # MusicalParams 没有 energy 字段：density 是映射层对 energy 的直接投影，
    # 这里反归一到 0..1 作为鼓型档位选择依据。
    energy = max(0.0, min(1.0, (float(params.density) - 0.2) / 0.6))

    if params.style == "us_swing":
        for bar, chord in enumerate(chords):
            _us_drum_pattern(events, bar, total_beats)
            if improv and bar % 2 == 1:
                _improv_fill(events, bar, total_beats)
            next_chord = chords[(bar + 1) % len(chords)]
            _us_walking_bass(events, bar, chord, next_chord, total_beats)
            _us_comp(events, bar, chord, total_beats)
    else:
        for bar, chord in enumerate(chords):
            pattern = _jp_drum_pattern(events, bar, energy, total_beats)
            if improv and bar % 2 == 1:
                _improv_fill(events, bar, total_beats)
            _jp_bass(events, bar, chord, pattern, total_beats)
            _jp_comp(events, bar, chord, pattern, energy, total_beats)
            _jp_pad(events, bar, chord, float(params.warmth), total_beats)

    events.sort(key=lambda e: (e.beat, e.bus, e.voice, e.pitch))
    if density_scale < 0.99:
        events = _apply_density_envelope(events, max(0.2, min(1.0, float(density_scale))))
    return events
