# -*- coding: utf-8 -*-
"""节奏与和声常驻层：鼓 + 贝斯 + comp + pad。

这一层完全不依赖 lead：即使 generate_lead 返回空列表，
鼓组、贝斯与和声仍会按拍网格完整推进，是房间里的“律动底座”。

两种风格（v4.4 拟人化律动重写）：
  jp_club_jazz —— half-time / bossa / four-on-the-floor 三档鼓型（按 energy 选）：
                  16 分 shaker / hihat 细密空气床、bossa 3-2 clave、
                  四踩 + 反拍拍手；贝斯 root-fifth+八度+半音经过音（走向下一小节）；
                  电钢 3/7/9/13 rootless comp 反拍切分，少而精；宽 Pad 铺底。
  us_swing     —— spang-a-lang ride + 三连音摇摆、脚踩镲 2/4、军鼓 ghost；
                  Walking Bass（每拍换音、级进 + 半音/五度接近下一根音）；
                  切分短促 comp（4 小节一句的 Charleston 变体）。

拟人化要点（全部落在严格网格内，保证 gate 网格校验通过）：
  - 力度用 _human_vel 做确定性微扰（bar/index 决定），模拟人手起伏，不用随机；
  - 重音分层（正拍重、反拍轻、ghost 更轻），避免所有音一律音量；
  - 鼓型按 energy 分档，comp 反拍、贝斯级进，共同在听感上托住 lead。
"""
from __future__ import annotations

from typing import List, Tuple

from jazzamb.contracts import MusicalParams, NoteEvent
from jazzamb.engine.harmony import (
    Chord,
    bass_pitch,
    comp_voicing_variant,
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


# 确定性力度微扰表：-2..+2 的小幅起伏，模拟人手力度差异，可完全复现。
_JITTER = (-2, 1, 0, 2, -1, 1, 0, -2, 2, 0, -1, 1, 0, 2, -1, -2)


def _human_vel(base: int, bar: int, idx: int, spread: float = 5.0) -> int:
    """在 base 附近做确定性力度起伏（不引入随机，保证同 seed/输入可复现）。

    idx 用 (bar*3 + 位置索引) 错位，避免各声部起伏完全同步（否则反而机械）。
    """
    step = _JITTER[(bar * 3 + idx * 5) % len(_JITTER)]  # -2..+2
    return int(max(1, min(127, round(base + step * (spread / 2.0)))))


def _nearest_pitch(pitch_class: int, center: int, low: int = 33, high: int = 55) -> int:
    """把 pitch class 放到 center 附近、[low, high] 内最接近的音高。"""
    candidates = [p for p in range(low, high + 1) if p % 12 == pitch_class % 12]
    if not candidates:
        return center
    return min(candidates, key=lambda p: (abs(p - center), p))


def _walking_approach(next_note: int, bar: int) -> int:
    """Walking bass 第 4 拍接近音：在下一根音下方/上方半音或五度之间轮换。

    样本的 walking bass 不是每小节都用同一个半音接近；Charlie 与
    us_swing 样本里常见「半音上下、五度上下」四种收尾。统一夹到 E1~G3。
    ref: us_charlie_drop2_C_iiV7I.mid
    ref: us_swing_AutumnLeaves.mid
    """
    deltas = (-1, 1, -5, 5)
    p = int(next_note) + deltas[bar % len(deltas)]
    while p < 33:
        p += 12
    while p > 55:
        p -= 12
    return int(p)


# --------------------------------------------------------------------------- #
# 鼓组
# --------------------------------------------------------------------------- #
def _jp_shaker_bed(events: List[NoteEvent], start: float, bar: int, subdivision: int,
                   accent: int, ghost: int, total_beats: float) -> None:
    """16 分 / 8 分 shaker 床：正拍重音、换拍轻音，给房间一层细密空气感。"""
    if subdivision <= 0:
        return
    step = 4.0 / subdivision  # 16 分=0.25，8 分=0.5
    for i in range(subdivision):
        if i % 4 == 0:
            v = accent
        elif i % 2 == 0:
            v = ghost + 6
        else:
            v = ghost
        _add(events, start + i * step, SHAKER, 0.1, _human_vel(v, bar, i, 4),
             "rhythm", "drums", total_beats)


def _jp_drum_pattern(
    events: List[NoteEvent], bar: int, energy: float, total_beats: float
) -> str:
    """jp 鼓型：按 energy 选 half-time / bossa / four-on-the-floor，各带拟人力度。"""
    start = bar * 4.0
    if energy < 0.35:
        pattern = "half-time"
        # 8 分 shaker 铺底（稀疏），底鼓 1、军鼓 3，形成半拍拖沓感
        _jp_shaker_bed(events, start, bar, 8, accent=42, ghost=27, total_beats=total_beats)
        _add(events, start + 0.0, KICK, 0.5, _human_vel(104, bar, 0, 5), "rhythm", "drums", total_beats)
        _add(events, start + 2.75, KICK, 0.3, _human_vel(58, bar, 1, 6), "rhythm", "drums", total_beats)
        _add(events, start + 2.0, SNARE, 0.4, _human_vel(84, bar, 2, 5), "rhythm", "drums", total_beats)
        # 8 分踩镲点亮反拍，3.5 开镲透气
        for k, off in enumerate((0.5, 1.5, 2.5)):
            _add(events, start + off, CLOSED_HAT, 0.18, _human_vel(48, bar, 3 + k, 5), "rhythm", "drums", total_beats)
        _add(events, start + 3.5, OPEN_HAT, 0.5, _human_vel(50, bar, 6, 5), "rhythm", "drums", total_beats)
        _add(events, start + 3.75, RIM, 0.12, _human_vel(38, bar, 7, 6), "rhythm", "drums", total_beats)
    elif energy < 0.65:
        pattern = "bossa"
        # 16 分 shaker 连续；bossa 底鼓 1 与 3&（奇数小节加一下 2&）；rim 走 3-2 clave
        _jp_shaker_bed(events, start, bar, 16, accent=46, ghost=30, total_beats=total_beats)
        _add(events, start + 0.0, KICK, 0.4, _human_vel(94, bar, 0, 5), "rhythm", "drums", total_beats)
        _add(events, start + 2.5, KICK, 0.35, _human_vel(82, bar, 1, 5), "rhythm", "drums", total_beats)
        if bar % 2 == 1:
            _add(events, start + 1.5, KICK, 0.3, _human_vel(66, bar, 2, 6), "rhythm", "drums", total_beats)
        clave = (0.0, 1.5, 3.0) if bar % 2 == 0 else (1.0, 2.5)
        for k, off in enumerate(clave):
            _add(events, start + off, RIM, 0.18, _human_vel(74, bar, 3 + k, 5), "rhythm", "drums", total_beats)
        # 轻 closed hat 定住反拍，避免 shaker 稍显糊
        for k, off in enumerate((0.5, 1.5, 2.5, 3.5)):
            _add(events, start + off, CLOSED_HAT, 0.14, _human_vel(40, bar, 6 + k, 5), "rhythm", "drums", total_beats)
    else:
        pattern = "four-on-the-floor"
        # 16 分 closed hat（8 分重音），四踩底鼓，拍手 2/4，3.5 开镲
        for i in range(16):
            v = 74 if i % 4 == 0 else (54 if i % 2 == 0 else 36)
            _add(events, start + i * 0.25, CLOSED_HAT, 0.1, _human_vel(v, bar, i, 4),
                 "rhythm", "drums", total_beats)
        for b in range(4):
            _add(events, start + b, KICK, 0.25, _human_vel(108, bar, b, 4), "rhythm", "drums", total_beats)
        for b in (1, 3):
            _add(events, start + b, CLAP, 0.25, _human_vel(96, bar, b, 5), "rhythm", "drums", total_beats)
        _add(events, start + 3.5, OPEN_HAT, 0.35, _human_vel(58, bar, 9, 5), "rhythm", "drums", total_beats)
        # bossa 变体：每 4 小节把 rim 从 3.0 提前到 2.5，并补一个 3.75 的
        # 弱起 shaker，保留 16 分直网格（样本 bossa 的 16 分拟合 86.6%）。
        # ref: bossa_GirlFromIpanema.mid
        if bar % 4 == 3:
            _add(events, start + 2.5, RIM, 0.12, _human_vel(58, bar, 10, 5),
                 "rhythm", "drums", total_beats)
            _add(events, start + 3.75, SHAKER, 0.08, _human_vel(40, bar, 11, 4),
                 "rhythm", "drums", total_beats)
    return pattern


def _us_drum_pattern(
    events: List[NoteEvent], bar: int, total_beats: float
) -> None:
    """us_swing 鼓型：spang-a-lang ride（正拍+三连音后半拍）、脚踩镲与军鼓 2/4、轻踩底鼓。"""
    start = bar * 4.0
    # Ride：每拍正拍重音（1、3 更重），每拍 2/3 处轻“哒”，构成摇摆的“哒-哒”
    for b in range(4):
        accent = 96 if b in (0, 2) else 82
        _add(events, start + b, RIDE, 0.2, _human_vel(accent, bar, b, 5), "rhythm", "drums", total_beats)
        _add(events, start + b + SWING_OFFBEAT, RIDE, 0.16, _human_vel(60, bar, b + 4, 5),
             "rhythm", "drums", total_beats)
    # 脚踩镲 + 军鼓落 2/4 拍
    for b in (1, 3):
        _add(events, start + b, PEDAL_HAT, 0.18, _human_vel(56, bar, b, 5), "rhythm", "drums", total_beats)
        _add(events, start + b, SNARE, 0.2, _human_vel(86, bar, b, 5), "rhythm", "drums", total_beats)
    # 轻踩底鼓（feathered），每 4 小节第一拍给一个轻“炸点”，保持脉冲又不压 lead
    for b in range(4):
        v = 58 if (b == 0 and bar % 4 == 0) else (40 if b != 0 else 44)
        _add(events, start + b, KICK, 0.16, _human_vel(v, bar, b, 4), "rhythm", "drums", total_beats)
    # 军鼓 ghost：落在三连音后半的偶发轻点，制造摇摆的“呼吸”
    if bar % 2 == 0:
        _add(events, start + 1 + SWING_OFFBEAT, SNARE, 0.1, _human_vel(34, bar, 9, 4),
             "rhythm", "drums", total_beats)
    if bar % 4 == 3:
        _add(events, start + 3 + SWING_OFFBEAT, SNARE, 0.1, _human_vel(38, bar, 11, 4),
             "rhythm", "drums", total_beats)
    # 两小节一次的 bebop 小炸点：底鼓落在 2+2/3，rim 落在 3+2/3，
    # 保留 spang-a-lang 主型，只增加段落尾部的推动。
    # ref: us_swing_TakeTheATrain.mid
    if bar % 2 == 1:
        _add(events, start + 2.0 + SWING_OFFBEAT, KICK, 0.12,
             _human_vel(48, bar, 12, 5), "rhythm", "drums", total_beats)
        _add(events, start + 3.0 + SWING_OFFBEAT, RIM, 0.1,
             _human_vel(32, bar, 13, 5), "rhythm", "drums", total_beats)


# --------------------------------------------------------------------------- #
# 贝斯
# --------------------------------------------------------------------------- #
def _jp_bass(
    events: List[NoteEvent], bar: int, chord: Chord, next_chord: Chord,
    pattern: str, total_beats: float
) -> None:
    """jp：主音 pedal 长音打底 + 根音/五度/八度/半音经过音，向下一小节根音推进。"""
    start = bar * 4.0
    root = bass_pitch(chord, 2)
    fifth = _nearest_pitch((chord.root + 7) % 12, root + 7)
    octave = root + 12

    # 主音 pedal：低频长音铺满整小节，音量很低，只提供“地面感”
    pedal = 12 * 2 + 9  # A1 = 33
    _add(events, start, pedal, 4.0, 40, "rhythm", "bass", total_beats)

    if pattern == "half-time":
        line = ((0.0, root, 1.75, 90), (2.0, fifth, 0.9, 74))
    elif pattern == "bossa":
        line = ((0.0, root, 1.4, 94), (1.5, fifth, 0.7, 78), (2.5, octave, 0.7, 82))
        # bossa 样本的 16 分网格很稳定：每 4 小节加入 9 音或 2.75 拍经过音，
        # 让根音-五度-八度的骨架多一点呼吸，但仍落在 16 分网格。
        # ref: bossa_GirlFromIpanema.mid
        ninth = _nearest_pitch((chord.root + 2) % 12, root + 14)
        if bar % 4 == 1:
            line = ((0.0, root, 1.4, 94), (1.5, fifth, 0.7, 78), (2.5, ninth, 0.7, 80))
        elif bar % 4 == 3:
            line = line + ((2.75, ninth, 0.25, 62),)
    else:
        line = ((0.0, root, 0.95, 96), (1.0, fifth, 0.95, 80), (2.0, octave, 0.95, 86))
    # 经过音：贴着「下一小节真正的起手根音」取相邻半音或五度，
    # 保证落到下一根音是级进，同时避免每小节都用同一个半音收尾。
    next_note = bass_pitch(next_chord, 2)
    approach = _walking_approach(next_note, bar) if pattern != "half-time" else (
        next_note + 1 if line[-1][1] > next_note else next_note - 1
    )
    if approach < 33:
        approach += 12
    line = line + ((3.5 if pattern != "four-on-the-floor" else 3.0, approach, 0.5, 70),)
    for off, pitch, dur, vel in line:
        _add(events, start + off, pitch, dur, _human_vel(vel, bar, int(off * 4), 5),
             "rhythm", "bass", total_beats)


def _us_walking_bass(
    events: List[NoteEvent],
    bar: int,
    chord: Chord,
    next_chord: Chord,
    total_beats: float,
) -> None:
    """us：四分音符 Walking Bass —— 根音、级进和弦音、半音/五度接近下一小节根音。

    每拍一个音（0/1/2/3），第 2、3 拍在和弦音里取级进让线条连贯，
    第 4 拍用半音或五度从下方接近 next_root，形成 walking 的“呼吸—落地”。
    """
    start = bar * 4.0
    root = bass_pitch(chord, 2)
    pcs = [chord.root + iv for iv in chord.intervals]
    third_pc = next((p for p in pcs if (p - chord.root) % 12 in (3, 4)), chord.root + 4)
    fifth_pc = chord.root + 7
    seventh_pc = next((p for p in pcs if (p - chord.root) % 12 in (10, 11)), chord.root + 10)

    third = _nearest_pitch(third_pc, root + 5)
    fifth = _nearest_pitch(fifth_pc, root + 7)
    seventh = _nearest_pitch(seventh_pc, root + 3)

    # 第 2、3 拍取级进和弦音；每 4 小节句尾换个色彩音避免死板
    mid1 = third if abs(third - root) <= abs(fifth - root) else fifth
    mid2 = seventh if bar % 2 == 0 else fifth
    if bar % 4 == 3:
        mid2 = _nearest_pitch(third_pc, root + 9) if (third_pc - root) % 12 else mid2
    # 样本 walking bass 的第三音常是 9 度而非七度；每 4 小节用一次，
    # 让线条从根-三-五-九滑向下一小节，不改变每拍一音的骨架。
    # ref: us_swing_FlyMeToTheMoon.mid
    if bar % 4 == 1:
        ninth_pc = (chord.root + 2) % 12
        mid2 = _nearest_pitch(ninth_pc, root + 14)

    # 第 4 拍贴着「下一小节真正的起手根音」：半音/五度上下轮换，
    # 比固定半音更接近样本里的 walking 收尾。
    # ref: us_charlie_drop3_D_iiV7I.mid
    next_note = bass_pitch(next_chord, 2)
    approach = _walking_approach(next_note, bar)
    if approach < 33:
        approach += 12

    line: Tuple[Tuple[float, int, int], ...] = (
        (0.0, root, 96),
        (1.0, mid1, 82),
        (2.0, mid2, 88),
        (3.0, approach, 74),
    )
    for off, pitch, vel in line:
        _add(events, start + off, pitch, 0.95, _human_vel(vel, bar, int(off), 5),
             "rhythm", "bass", total_beats)


# --------------------------------------------------------------------------- #
# 电钢 comp
# --------------------------------------------------------------------------- #
def _jp_comp(
    events: List[NoteEvent], bar: int, chord: Chord, pattern: str, energy: float, total_beats: float
) -> None:
    """jp：电钢 3/7/9/13 rootless，反拍切分、少而精，随鼓型给不同击打；
    voicing 按小节轮换（3 套），避免长循环完全重复。"""
    start = bar * 4.0
    voicing = comp_voicing_variant(chord, bar % 3)
    if pattern == "half-time":
        hits = ((0.75, 0.5), (2.5, 0.75))
    elif pattern == "bossa":
        # 反拍切分：奇数小节换一套落点，避免两小节一模一样
        hits = ((0.5, 0.5), (1.75, 0.5), (2.5, 0.5), (3.75, 0.4))
        if bar % 2 == 1:
            hits = ((0.75, 0.5), (1.5, 0.5), (3.0, 0.5))
    else:
        # 四踩时 comp 落在每拍反拍，短促有力
        hits = ((0.75, 0.3), (1.5, 0.3), (2.75, 0.3), (3.5, 0.3))

    base_vel = 58 + int(18 * energy)
    for hi, (offset, dur) in enumerate(hits):
        for i, pitch in enumerate(voicing):
            vel = base_vel - i * 4 + _JITTER[(bar * 3 + hi * 5 + i) % len(_JITTER)]
            _add(events, start + offset, pitch, dur, vel, "harmony", "comp", total_beats)


_US_COMP_PATTERNS: Tuple[Tuple[Tuple[float, float], ...], ...] = (
    ((0.0, 0.7), (1.0 + SWING_OFFBEAT, 0.45), (3.0, 0.5)),
    ((SWING_OFFBEAT, 0.45), (1.0, 0.7), (2.0 + SWING_OFFBEAT, 0.5)),
    ((0.0, 0.55), (2.0, 0.6)),
    ((1.0 + SWING_OFFBEAT, 0.5), (2.0, 0.55), (3.0 + SWING_OFFBEAT, 0.4)),
)


def _us_comp(events: List[NoteEvent], bar: int, chord: Chord, total_beats: float) -> None:
    """us：swing 切分 comp——4 小节一句的 Charleston 变体，全部落在三连音摇摆网格。"""
    start = bar * 4.0
    voicing = comp_voicing(chord)
    hits = _US_COMP_PATTERNS[bar % len(_US_COMP_PATTERNS)]
    for hi, (offset, dur) in enumerate(hits):
        base = 76 - hi * 3
        for i, pitch in enumerate(voicing):
            vel = base - i * 5 + _JITTER[(bar * 3 + hi * 5 + i) % len(_JITTER)]
            _add(events, start + offset, pitch, dur, vel, "harmony", "comp", total_beats)


# --------------------------------------------------------------------------- #
# Pad
# --------------------------------------------------------------------------- #
def _jp_pad(events: List[NoteEvent], bar: int, chord: Chord, warmth: float, total_beats: float) -> None:
    """jp：宽合成 Pad 长音铺底，每小节一个和弦，带轻微力度呼吸。"""
    start = bar * 4.0
    voicing = pad_voicing(chord)
    vel = 32 + int(12 * warmth)
    for i, pitch in enumerate(voicing):
        _add(events, start, pitch, 4.0, vel - min(i, 3) + _JITTER[(bar + i) % len(_JITTER)],
             "harmony", "pad", total_beats)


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


def _apply_motion_groove(events: List[NoteEvent], motion: dict, total_beats: float) -> List[NoteEvent]:
    """按运动特征调整鼓组细分与 ghost note。

    - half_time / eighth：把 hats/shaker 从 16 分网格抽稀；
    - sixteenth：保留 16 分细网格；
    - syncopated：保留细网格并补弱拍 ghost；
    - groove_stability 低时额外补 ghost，制造更即兴的切分感。
    """
    if not isinstance(motion, dict) or not motion:
        return events
    params = motion.get("params") if isinstance(motion.get("params"), dict) else {}
    subdivision = str(motion.get("subdivision") or params.get("subdivision") or "")
    try:
        stability = float(params.get(
            "groove_stability", motion.get("groove_stability", motion.get("regularity", 0.5))
        ))
    except (TypeError, ValueError):
        stability = 0.5
    if not subdivision and stability >= 0.6:
        return events

    hat_pitches = {CLOSED_HAT, PEDAL_HAT, OPEN_HAT, SHAKER}
    if subdivision in ("half_time", "eighth"):
        filtered: List[NoteEvent] = []
        for event in events:
            if event.voice == "drums" and event.pitch in hat_pitches:
                step16 = int(round((event.beat % 4.0) * 4.0))
                if subdivision == "half_time" and step16 % 4 != 0:
                    continue
                if subdivision == "eighth" and step16 % 2 != 0:
                    continue
            filtered.append(event)
        events = filtered

    if subdivision == "syncopated" or stability < 0.60:
        bars = max(1, int(round(total_beats / 4.0)))
        offsets = (0.75, 1.75, 2.75, 3.75) if subdivision == "syncopated" else (1.75, 3.5)
        for bar in range(bars):
            for index, offset in enumerate(offsets):
                beat = round(bar * 4.0 + offset, 4)
                if not any(round(beat - e.beat, 3) == 0 for e in events if e.voice == "drums"):
                    _add(events, beat, SNARE, 0.08, _human_vel(30, bar, index + 20, 3),
                         "rhythm", "drums", total_beats)
    return events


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

    # 运动特征优先：用户的动作轨迹（2~3 秒窗口）决定节奏密度与细分。
    motion = {}
    try:
        from jazzamb.engine.motif_bank import get_motion_features
        motion = get_motion_features() or {}
    except Exception:
        motion = {}
    motion_params = motion.get("params") if isinstance(motion.get("params"), dict) else {}
    if motion_params:
        try:
            _md = max(0.0, min(1.0, float(motion_params.get("density", 0.5))))
            density_scale = min(float(density_scale), max(0.2, 0.15 + 0.85 * _md))
        except (TypeError, ValueError):
            pass
    else:
        # 兼容旧版 sensor 映射（没有 motion 数据时才回退）。
        try:
            from jazzamb.engine.motif_bank import get_sensor_modulation
            _sensor_mod = get_sensor_modulation() or {}
        except Exception:
            _sensor_mod = {}
        if _sensor_mod:
            _sd = max(0.0, min(1.0, float(_sensor_mod.get("density", 0.5))))
            density_scale = max(0.2, min(1.0, 0.15 + 0.85 * _sd))

    total_beats = bars * 4.0
    events: List[NoteEvent] = []
    chords = progression_for(params.style, bars)
    # MusicalParams 没有 energy 字段：density 是映射层对 energy 的直接投影，
    # 这里反归一到 0..1 作为鼓型档位选择依据；有 motion 时以动作密度为准。
    energy_basis = float(params.density)
    if motion_params.get("density") is not None:
        try:
            energy_basis = float(motion_params.get("density"))
        except (TypeError, ValueError):
            pass
    # 运动细分直接决定 jp 鼓型档位（half-time / bossa / four-on-floor）。
    motion_subdivision = str(motion_params.get("subdivision") or motion.get("subdivision") or "")
    if motion_subdivision == "half_time":
        energy_basis = min(energy_basis, 0.30)
    elif motion_subdivision == "eighth":
        energy_basis = min(max(energy_basis, 0.35), 0.60)
    elif motion_subdivision in ("sixteenth", "syncopated"):
        energy_basis = max(energy_basis, 0.70)
    energy = max(0.0, min(1.0, (energy_basis - 0.2) / 0.6))

    # 用户通过手机打击垫 / 步进序列录制的律动优先。
    # 没有 current.json 或没有 rhythm 时 user_groove 为 None，完全保持原逻辑。
    user_groove = None
    try:
        from jazzamb.engine.motif_bank import get_rhythm_pattern
        user_groove = get_rhythm_pattern()
    except Exception:
        user_groove = None

    if user_groove is not None:
        from jazzamb.engine.motif_bank import render_bass_events, render_drum_events
        events.extend(render_drum_events(params, bars, user_groove))
        events.extend(render_bass_events(params, bars, user_groove))
        pattern_label = "bossa" if energy < 0.65 else "four-on-the-floor"
        if params.style == "us_swing":
            for bar, chord in enumerate(chords):
                _us_comp(events, bar, chord, total_beats)
        else:
            for bar, chord in enumerate(chords):
                _jp_comp(events, bar, chord, pattern_label, energy, total_beats)
                _jp_pad(events, bar, chord, float(params.warmth), total_beats)
    elif params.style == "us_swing":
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
            next_chord = chords[(bar + 1) % len(chords)]
            _jp_bass(events, bar, chord, next_chord, pattern, total_beats)
            _jp_comp(events, bar, chord, pattern, energy, total_beats)
            _jp_pad(events, bar, chord, float(params.warmth), total_beats)

    events.sort(key=lambda e: (e.beat, e.bus, e.voice, e.pitch))
    events = _apply_motion_groove(events, motion, total_beats)
    if density_scale < 0.99:
        events = _apply_density_envelope(events, max(0.2, min(1.0, float(density_scale))))
    return events
