# -*- coding: utf-8 -*-
"""多角色缓存池（Role Cache）—— JazzAmbient v4.1 规范 2.2 B。

按 `(style, role, mood_bucket)` 分桶预生成/预备片段，避免“同一循环连播发腻”：

    role：intro / groove_base / melody_phrase / improv_fill / transition / outro
    style：jp_club_jazz / us_swing
    mood_bucket：low / mid / high（由 energy 或情绪词映射）

每个桶默认 3 条变体（>= 2~3），变体不是空壳：每条都带真实的 NoteEvent 事件流，
并在鼓型、贝斯走位、和声切分、旋律轮廓、Fill 位置等结构维度上真正不同。

用法：
    cache = RoleCache()
    variants = cache.get("jp_club_jazz", Role.GROOVE_BASE, "mid")
    v = cache.get_variant("jp_club_jazz", "groove_base", "mid")   # 自动轮换
    print(cache.stats())
"""
from __future__ import annotations

import random
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

from jazzamb.contracts import NoteEvent, Role
from jazzamb.engine.harmony import (
    bass_pitch,
    comp_voicing,
    pad_voicing,
    progression_for,
    scale_pitches,
)

__all__ = ["RoleCache", "RoleVariant", "BucketStats", "mood_bucket_for", "DEFAULT_ROLES", "DEFAULT_STYLES", "DEFAULT_MOOD_BUCKETS"]

# ---- GM 鼓音色（与 rhythm.py 保持一致，独立定义避免循环依赖） ----
KICK = 36
SNARE = 38
RIM = 37
CLAP = 39
CLOSED_HAT = 42
PEDAL_HAT = 44
OPEN_HAT = 46
CRASH = 49
RIDE = 51
TOM_LOW = 45
TOM_MID = 47
TOM_HIGH = 50
SHAKER = 70

DEFAULT_STYLES: Tuple[str, ...] = ("jp_club_jazz", "us_swing")
DEFAULT_ROLES: Tuple[str, ...] = (
    Role.INTRO.value,
    Role.GROOVE_BASE.value,
    Role.MELODY_PHRASE.value,
    Role.IMPROV_FILL.value,
    Role.TRANSITION.value,
    Role.OUTRO.value,
)
DEFAULT_MOOD_BUCKETS: Tuple[str, ...] = ("low", "mid", "high")

# 情绪桶 → 演奏强度/密度/力度偏移
BUCKET_PROFILE: Dict[str, Dict[str, float]] = {
    "low": {"energy": 0.22, "density": 0.55, "vel": -10.0},
    "mid": {"energy": 0.50, "density": 0.80, "vel": 0.0},
    "high": {"energy": 0.80, "density": 1.00, "vel": 8.0},
}

_STYLE_ALIASES = {
    "jp": "jp_club_jazz",
    "jp_club": "jp_club_jazz",
    "jp_club_jazz": "jp_club_jazz",
    "us": "us_swing",
    "swing": "us_swing",
    "us_swing": "us_swing",
}

_BUCKET_ALIASES = {
    "low": "low",
    "calm": "low",
    "chill": "low",
    "air": "low",
    "soft": "low",
    "mid": "mid",
    "medium": "mid",
    "warm": "mid",
    "focused": "mid",
    "focus": "mid",
    "high": "high",
    "bright": "high",
    "lively": "high",
    "energetic": "high",
}


def normalize_style(style: str) -> str:
    """风格简写归一。"""
    key = str(style or "").strip().lower()
    return _STYLE_ALIASES.get(key, key or "jp_club_jazz")


def mood_bucket_for(energy: Optional[float] = None, mood: Optional[str] = None) -> str:
    """把能量值/情绪词映射到 low / mid / high 情绪桶。"""
    if isinstance(energy, str) and mood is None:
        mood = energy
        energy = None
    if mood:
        key = str(mood).strip().lower()
        if key in _BUCKET_ALIASES:
            return _BUCKET_ALIASES[key]
    if energy is None:
        return "mid"
    value = max(0.0, min(1.0, float(energy)))
    if value < 0.34:
        return "low"
    if value < 0.67:
        return "mid"
    return "high"


def _role_value(role: Any) -> str:
    """Role 枚举 / 大小写字符串 → 标准 role 值。"""
    if isinstance(role, Role):
        return role.value
    key = str(role).strip().lower()
    if key.startswith("role."):
        key = key.split(".", 1)[1].lower()
    return Role(key).value


def _bucket_value(bucket: Any) -> str:
    if bucket is None:
        return "mid"
    if isinstance(bucket, (int, float)):
        return mood_bucket_for(energy=float(bucket))
    key = str(bucket).strip().lower()
    if key not in _BUCKET_ALIASES:
        raise ValueError(f"未知 mood_bucket: {bucket!r}（可选 low/mid/high）")
    return _BUCKET_ALIASES[key]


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
    """统一写入 NoteEvent，裁剪时值并丢弃越界事件。"""
    if beat < 0 or beat >= total_beats:
        return
    dur = max(0.05, min(float(duration), total_beats - beat))
    events.append(
        NoteEvent(
            beat=round(float(beat), 4),
            pitch=int(max(12, min(108, pitch))),
            duration=round(float(dur), 4),
            velocity=int(max(1, min(127, velocity))),
            bus=bus,
            voice=voice,
        )
    )


def _vel(base: int, bucket: str) -> int:
    return int(round(base + BUCKET_PROFILE[bucket]["vel"]))


def _chord(style: str, bar: int):
    return progression_for(style, bar + 1)[bar]


# --------------------------------------------------------------------------- #
# 各角色的真实事件流生成器
# --------------------------------------------------------------------------- #
def _gen_intro(style: str, bucket: str, variant: int, rng: random.Random) -> Tuple[int, Tuple[NoteEvent, ...], str]:
    """起手：稀疏铺底 + 根音 + 轻巧切分，建立调性与氛围。"""
    bars = (2, 3, 4)[variant % 3]
    total = bars * 4
    events: List[NoteEvent] = []
    comp_offsets = ((0.0,), (1.5, 3.0), (0.5, 2.5, 3.5))[variant % 3]
    pad_limit = 4 if bucket != "low" else 3
    for bar in range(bars):
        chord = _chord(style, bar)
        base = bar * 4
        for i, pitch in enumerate(pad_voicing(chord)[:pad_limit]):
            _add(events, base, pitch, 3.9, _vel(48 - i * 2, bucket), "harmony", "pad", total)
        _add(events, base, bass_pitch(chord, 2), 2.0 if bar % 2 == 0 else 3.5, _vel(72, bucket), "rhythm", "bass", total)
        if variant >= 1 or bucket != "low":
            for off in comp_offsets:
                for pitch in comp_voicing(chord):
                    _add(events, base + off, pitch, 0.4, _vel(56, bucket), "harmony", "comp", total)
        if variant == 2:
            for i in range(8):
                if rng.random() < BUCKET_PROFILE[bucket]["density"]:
                    _add(events, base + i * 0.5, SHAKER, 0.12, _vel(32, bucket), "rhythm", "drums", total)
    signature = f"intro:b{bars}:v{variant}:comp{len(comp_offsets)}:pad{pad_limit}"
    return bars, tuple(events), signature


def _gen_groove_base(style: str, bucket: str, variant: int, rng: random.Random) -> Tuple[int, Tuple[NoteEvent, ...], str]:
    """稳态循环底座：鼓组 + 贝斯 + comp + pad，结构随变体改变。"""
    bars = (4, 6, 8)[variant % 3]
    total = bars * 4
    events: List[NoteEvent] = []

    drum_style = ("half_time", "bossa", "four_on_floor")[variant % 3]
    if bucket == "high" and drum_style == "half_time":
        drum_style = "bossa"
    if bucket == "low" and drum_style == "four_on_floor":
        drum_style = "bossa"
    bass_style = ("root_fifth", "pedal", "walking")[variant % 3]
    comp_style = ("offbeat", "push", "sparse")[variant % 3]
    comp_offsets = {
        "offbeat": (1.5, 3.5),
        "push": (0.75, 2.25),
        "sparse": (3.5,),
    }[comp_style]

    for bar in range(bars):
        chord = _chord(style, bar)
        base = bar * 4

        # 鼓组
        if style == "us_swing":
            for beat in range(4):
                _add(events, base + beat, RIDE, 0.3, _vel(62, bucket), "rhythm", "drums", total)
                _add(events, base + beat + 2.0 / 3.0, RIDE, 0.18, _vel(42, bucket), "rhythm", "drums", total)
            _add(events, base + 1, PEDAL_HAT, 0.3, _vel(54, bucket), "rhythm", "drums", total)
            _add(events, base + 3, PEDAL_HAT, 0.3, _vel(54, bucket), "rhythm", "drums", total)
            if bar % 2 == 1:
                _add(events, base + 2 + 2.0 / 3.0, SNARE, 0.2, _vel(66, bucket), "rhythm", "drums", total)
        elif drum_style == "half_time":
            _add(events, base + 0, KICK, 0.5, _vel(102, bucket), "rhythm", "drums", total)
            _add(events, base + 2, SNARE, 0.5, _vel(82, bucket), "rhythm", "drums", total)
            for beat in range(4):
                _add(events, base + beat, CLOSED_HAT, 0.22, _vel(62 if beat % 2 == 0 else 48, bucket), "rhythm", "drums", total)
            _add(events, base + 3.5, OPEN_HAT, 0.4, _vel(46, bucket), "rhythm", "drums", total)
        elif drum_style == "bossa":
            _add(events, base + 0, KICK, 0.5, _vel(92, bucket), "rhythm", "drums", total)
            _add(events, base + 2.5, KICK, 0.5, _vel(84, bucket), "rhythm", "drums", total)
            for off in (0.5, 1.5, 3.0):
                _add(events, base + off, RIM, 0.25, _vel(74, bucket), "rhythm", "drums", total)
            for beat in range(4):
                _add(events, base + beat, CLOSED_HAT, 0.2, _vel(56, bucket), "rhythm", "drums", total)
            if bucket != "low":
                for i in range(16):
                    _add(events, base + i * 0.25, SHAKER, 0.1, _vel(40 if i % 2 == 0 else 30, bucket), "rhythm", "drums", total)
        else:  # four_on_floor
            for beat in range(4):
                _add(events, base + beat, KICK, 0.25, _vel(106, bucket), "rhythm", "drums", total)
            for off in (1, 3):
                _add(events, base + off, CLAP, 0.25, _vel(94, bucket), "rhythm", "drums", total)
            for i in range(8):
                beat = base + i * 0.5
                if abs((i - 7)) < 1e-9:
                    _add(events, beat, OPEN_HAT, 0.4, _vel(56, bucket), "rhythm", "drums", total)
                else:
                    _add(events, beat, CLOSED_HAT, 0.18, _vel(66 if i % 2 == 0 else 44, bucket), "rhythm", "drums", total)

        # 贝斯
        root = bass_pitch(chord, 2)
        third_iv = next((iv for iv in chord.intervals if iv % 12 in (3, 4)), 4)
        if bass_style == "root_fifth":
            _add(events, base + 0, root, 1.75, _vel(74, bucket), "rhythm", "bass", total)
            _add(events, base + 2, root + 7, 1.75, _vel(68, bucket), "rhythm", "bass", total)
        elif bass_style == "pedal":
            _add(events, base + 0, root, 3.7, _vel(72, bucket), "rhythm", "bass", total)
            _add(events, base + 2.5, root + 12, 0.35, _vel(60, bucket), "rhythm", "bass", total)
        else:  # walking
            for i, interval in enumerate((0, third_iv, 7, 10)):
                _add(events, base + i, root + interval, 0.9, _vel(70 + (4 if i == 0 else 0), bucket), "rhythm", "bass", total)

        # 和声 comp / pad
        for off in comp_offsets:
            for pitch in comp_voicing(chord):
                _add(events, base + off, pitch, 0.35, _vel(54, bucket), "harmony", "comp", total)
        if bucket != "low":
            for pitch in pad_voicing(chord)[:3]:
                _add(events, base, pitch, 3.8, _vel(40, bucket), "harmony", "pad", total)

    signature = f"groove:{drum_style}:{bass_style}:{comp_style}:b{bars}"
    return bars, tuple(events), signature


# 旋律轮廓： (相对音阶级数, 时值/拍)
_MELODY_CONTOURS = (
    ((0, 0.5), (2, 0.5), (4, 0.75), (2, 0.5), (-1, 1.0), (0, 1.5)),
    ((0, 0.75), (3, 0.5), (2, 0.5), (5, 1.0), (4, 0.5), (2, 1.25)),
    ((0, 0.5), (1, 0.25), (2, 0.25), (4, 0.75), (3, 0.5), (2, 1.0), (0, 1.5)),
)


def _scale_index(scale: Sequence[int], center: int) -> int:
    return min(range(len(scale)), key=lambda i: (abs(scale[i] - center), i))


def _gen_melody_phrase(style: str, bucket: str, variant: int, rng: random.Random) -> Tuple[int, Tuple[NoteEvent, ...], str]:
    """曲调层：可记忆的动机轮廓（级进 + 跳进 + 句尾落点）。"""
    bars = (2, 4, 4)[variant % 3]
    total = bars * 4
    events: List[NoteEvent] = []
    scale = scale_pitches(style, 60, 88)
    center = 69 if style == "jp_club_jazz" else 65
    center_idx = _scale_index(scale, center)
    start_offset = (0.0, 0.5, 0.25)[variant % 3]

    for cell, cell_start in enumerate(range(0, bars, 2)):
        contour = _MELODY_CONTOURS[(variant + cell) % len(_MELODY_CONTOURS)]
        beat = cell_start * 4 + start_offset
        for n, (degree, duration) in enumerate(contour):
            idx = (center_idx + degree + cell) % len(scale)
            _add(
                events,
                beat,
                scale[idx],
                duration,
                _vel(82 if n == 0 else 72, bucket),
                "lead",
                "lead",
                total,
            )
            beat += duration

    # 轻和声/低音承托（低留白桶只留骨架，但保留贝斯根音形成二声部）
    for bar in range(bars):
        chord = _chord(style, bar)
        _add(events, bar * 4, bass_pitch(chord, 2), 3.6, _vel(58, bucket), "rhythm", "bass", total)
        if bucket != "low":
            for pitch in comp_voicing(chord):
                _add(events, bar * 4, pitch, 3.5, _vel(42, bucket), "harmony", "comp", total)

    signature = f"melody:v{variant}:b{bars}:contour{len(_MELODY_CONTOURS[(variant) % 3])}"
    return bars, tuple(events), signature


def _gen_improv_fill(style: str, bucket: str, variant: int, rng: random.Random) -> Tuple[int, Tuple[NoteEvent, ...], str]:
    """即兴/节奏发挥：旋律跑句 + 切分 + 鼓组 Fill，曲调与节奏双维度变化。"""
    bars = (2, 3, 4)[variant % 3]
    total = bars * 4
    events: List[NoteEvent] = []
    scale = scale_pitches(style, 67, 91)
    center = 74 if style == "jp_club_jazz" else 70
    center_idx = _scale_index(scale, center)
    lead_style = ("rising_run", "syncopated_stabs", "enclosure_motif")[variant % 3]

    for bar in range(bars):
        base = bar * 4
        # 底座鼓组：比 groove 更紧、更有推进
        for beat in range(4):
            _add(events, base + beat, KICK, 0.2, _vel(104, bucket), "rhythm", "drums", total)
        for off in (1, 3):
            _add(events, base + off, SNARE, 0.2, _vel(88, bucket), "rhythm", "drums", total)
        for i in range(8):
            _add(events, base + i * 0.5, CLOSED_HAT, 0.12, _vel(60 if i % 2 == 0 else 40, bucket), "rhythm", "drums", total)
        # 贝斯切分
        chord = _chord(style, bar)
        root = bass_pitch(chord, 2)
        for off, interval, dur in ((0.0, 0, 0.75), (1.75, 7, 0.5), (2.5, 10, 0.75), (3.5, 12, 0.4)):
            _add(events, base + off, root + interval, dur, _vel(72, bucket), "rhythm", "bass", total)
        # 和声短促回应
        for off in (0.75, 2.25):
            for pitch in comp_voicing(chord):
                _add(events, base + off, pitch, 0.25, _vel(58, bucket), "harmony", "comp", total)

    # 主奏跑句
    if lead_style == "rising_run":
        for cell in range(bars):
            beat = cell * 4.0
            for i in range(8):
                degree = i if cell % 2 == 0 else 7 - i
                _add(events, beat + i * 0.5, scale[(center_idx + degree) % len(scale)], 0.45, _vel(84 if i % 4 == 0 else 70, bucket), "lead", "lead", total)
    elif lead_style == "syncopated_stabs":
        cell_offsets = (0.0, 0.25, 0.75, 1.5, 2.25, 2.75, 3.5)
        degrees = (0, 2, 1, 4, 3, 5, 4)
        for bar in range(bars):
            for off, degree in zip(cell_offsets, degrees):
                _add(events, bar * 4 + off, scale[(center_idx + degree + bar) % len(scale)], 0.2, _vel(80, bucket), "lead", "lead", total)
    else:  # enclosure_motif
        motif = ((0, 0.5), (3, 0.25), (-1, 0.25), (2, 0.5), (1, 0.5), (4, 0.5))
        for cell in range(bars):
            beat = cell * 4.0
            for degree, duration in motif:
                _add(events, beat, scale[(center_idx + degree + cell) % len(scale)], duration, _vel(76, bucket), "lead", "lead", total)
                beat += duration + (0.25 if cell % 2 else 0.0)

    # 最后一小节鼓组 Fill
    fill_base = (bars - 1) * 4 + 2
    for i in range(6):
        _add(events, fill_base + i * 0.25, SNARE, 0.18, _vel(70 + i * 5, bucket), "rhythm", "drums", total)
    for i, tom in enumerate((TOM_HIGH, TOM_MID, TOM_LOW)):
        _add(events, fill_base + 1.5 + i * 0.25, tom, 0.2, _vel(92, bucket), "rhythm", "drums", total)

    signature = f"improv:{lead_style}:b{bars}:fill16"
    return bars, tuple(events), signature


def _gen_transition(style: str, bucket: str, variant: int, rng: random.Random) -> Tuple[int, Tuple[NoteEvent, ...], str]:
    """过渡：承上启下的 1~2 小节，制造“乐队换曲”的自然缝隙。"""
    bars = 1 if variant % 3 == 0 else 2
    total = bars * 4
    events: List[NoteEvent] = []
    trans_style = ("cymbal_swell", "chromatic_walk", "filter_break")[variant % 3]

    for bar in range(bars):
        base = bar * 4
        chord = _chord(style, bar)
        root = bass_pitch(chord, 2)
        # 长音铺底
        for i, pitch in enumerate(pad_voicing(chord)[:4]):
            _add(events, base, pitch, 3.9, _vel(46 - i, bucket), "harmony", "pad", total)
        if trans_style == "cymbal_swell":
            _add(events, base, CRASH, 2.0, _vel(72 + bar * 8, bucket), "rhythm", "drums", total)
            for i in range(8):
                _add(events, base + i * 0.5, OPEN_HAT, 0.2, _vel(36 + i * 4, bucket), "rhythm", "drums", total)
            for i in range(8):
                _add(events, base + i * 0.5, root + i, 0.4, _vel(58 + i * 3, bucket), "rhythm", "bass", total)
        elif trans_style == "chromatic_walk":
            for i in range(8):
                _add(events, base + i * 0.5, root - i, 0.4, _vel(64 - i * 2, bucket), "rhythm", "bass", total)
            for off in (1.5, 3.0):
                for pitch in comp_voicing(chord):
                    _add(events, base + off, pitch, 0.3, _vel(50, bucket), "harmony", "comp", total)
        else:  # filter_break
            _add(events, base, KICK, 0.5, _vel(96, bucket), "rhythm", "drums", total)
            for i in range(8):
                _add(events, base + i * 0.5, RIM, 0.12, _vel(44 + i * 2, bucket), "rhythm", "drums", total)
            _add(events, base, root, 3.8, _vel(66, bucket), "rhythm", "bass", total)

    signature = f"transition:{trans_style}:b{bars}"
    return bars, tuple(events), signature


def _gen_outro(style: str, bucket: str, variant: int, rng: random.Random) -> Tuple[int, Tuple[NoteEvent, ...], str]:
    """收束：渐弱长音 + 最后一次和声落点，留出自然尾音。"""
    bars = 1 + (variant % 2)
    total = bars * 4
    events: List[NoteEvent] = []
    # 取各风格的主和弦（jp=Am9(13) / us=Fmaj9），保证尾声落回主音
    chord = progression_for(style, 3)[2]
    root = bass_pitch(chord, 2)

    pad = pad_voicing(chord)
    for i, pitch in enumerate(pad[:5]):
        _add(events, 0, pitch, total - 0.05, _vel(44 - i * 2, bucket), "harmony", "pad", total)
    _add(events, 0, root, total - 0.05, _vel(66, bucket), "rhythm", "bass", total)

    hit_offsets = ((0.0,), (0.0, 2.5), (0.0, 3.0))[variant % 3]
    for n, off in enumerate(hit_offsets):
        for pitch in comp_voicing(chord):
            _add(events, off, pitch, 1.2 if n == 0 else 0.8, _vel(48 - n * 6, bucket), "harmony", "comp", total)

    _add(events, 0, KICK, 0.4, _vel(78, bucket), "rhythm", "drums", total)
    _add(events, 0, RIDE, 0.5, _vel(40, bucket), "rhythm", "drums", total)
    if variant == 1:
        _add(events, 1.0, root + 24, 2.5, _vel(58, bucket), "lead", "lead", total)

    signature = f"outro:v{variant}:b{bars}:hits{len(hit_offsets)}"
    return bars, tuple(events), signature


_GENERATORS = {
    Role.INTRO.value: _gen_intro,
    Role.GROOVE_BASE.value: _gen_groove_base,
    Role.MELODY_PHRASE.value: _gen_melody_phrase,
    Role.IMPROV_FILL.value: _gen_improv_fill,
    Role.TRANSITION.value: _gen_transition,
    Role.OUTRO.value: _gen_outro,
}


@dataclass(frozen=True)
class RoleVariant:
    """一条可播放的角色片段（真实 NoteEvent 事件流 + 结构指纹）。"""

    style: str
    role: str
    mood_bucket: str
    index: int
    bars: int
    events: Tuple[NoteEvent, ...]
    signature: str
    meta: Dict[str, Any] = field(default_factory=dict)

    @property
    def note_count(self) -> int:
        return len(self.events)

    @property
    def variant_id(self) -> str:
        return f"{self.style}/{self.role}/{self.mood_bucket}#{self.index}"

    def __len__(self) -> int:
        """让片段可直接当作事件序列使用：len(variant) = 音符数。"""
        return len(self.events)

    def __iter__(self):
        return iter(self.events)

    def __getitem__(self, index: int) -> NoteEvent:
        return self.events[index]

    def summary(self) -> Dict[str, Any]:
        return {
            "variant_id": self.variant_id,
            "bars": self.bars,
            "notes": self.note_count,
            "signature": self.signature,
            "voices": self.meta.get("voices", []),
        }


class BucketStats(dict):
    """桶统计：底层是 (style, role, mood_bucket) -> 变体数 的扁平字典。

    兼容两种读取方式：
        stats[(style, role, bucket)]          # 扁平键
        stats[style][role][bucket]            # 嵌套视图
    """

    def _nested(self) -> Dict[str, Dict[str, Dict[str, int]]]:
        nested: Dict[str, Dict[str, Dict[str, int]]] = {}
        for (style, role, bucket), count in self.items():
            nested.setdefault(style, {}).setdefault(role, {})[bucket] = count
        return nested

    def __getitem__(self, key: Any) -> Any:
        if isinstance(key, str):
            nested = self._nested()
            if key in nested:
                return nested[key]
        return super().__getitem__(key)

    def get(self, key: Any, default: Any = None) -> Any:
        try:
            return self[key]
        except KeyError:
            return default

    def nested(self) -> Dict[str, Dict[str, Dict[str, int]]]:
        """显式返回 style → role → bucket → 变体数 的嵌套字典。"""
        return self._nested()


class RoleCache:
    """按 (style, role, mood_bucket) 分桶的多角色变体缓存池。"""

    def __init__(
        self,
        styles: Optional[Sequence[str]] = None,
        roles: Optional[Sequence[Any]] = None,
        mood_buckets: Optional[Sequence[str]] = None,
        variants_per_bucket: int = 3,
        seed: int = 20261127,
    ) -> None:
        self.styles = tuple(dict.fromkeys(normalize_style(s) for s in (styles or DEFAULT_STYLES)))
        self.roles = tuple(dict.fromkeys(_role_value(r) for r in (roles or DEFAULT_ROLES)))
        self.mood_buckets = tuple(dict.fromkeys(_bucket_value(b) for b in (mood_buckets or DEFAULT_MOOD_BUCKETS)))
        if int(variants_per_bucket) < 2:
            raise ValueError("variants_per_bucket 必须 >= 2（规范要求每个角色每桶至少 2~3 个变体）")
        self.variants_per_bucket = int(variants_per_bucket)

        self._buckets: Dict[Tuple[str, str, str], List[RoleVariant]] = {}
        self._cursors: Dict[Tuple[str, str, str], int] = defaultdict(int)
        rng = random.Random(seed)
        for style in self.styles:
            for role in self.roles:
                for bucket in self.mood_buckets:
                    variants = [
                        self._build_variant(style, role, bucket, index, rng)
                        for index in range(self.variants_per_bucket)
                    ]
                    self._buckets[(style, role, bucket)] = variants

    # ------------------------------------------------------------------ #
    def _build_variant(
        self,
        style: str,
        role: str,
        bucket: str,
        index: int,
        rng: random.Random,
    ) -> RoleVariant:
        generator = _GENERATORS[role]
        bars, events, signature = generator(style, bucket, index, rng)
        voices = sorted({e.voice for e in events})
        buses = sorted({e.bus for e in events})
        meta = {
            "note_count": len(events),
            "voices": voices,
            "buses": buses,
            "notes_per_bar": round(len(events) / max(1, bars), 2),
            "bucket_energy": BUCKET_PROFILE[bucket]["energy"],
        }
        return RoleVariant(
            style=style,
            role=role,
            mood_bucket=bucket,
            index=index,
            bars=bars,
            events=events,
            signature=signature,
            meta=meta,
        )

    def _key(self, style: Any, role: Any, mood_bucket: Any) -> Tuple[str, str, str]:
        key = (normalize_style(style), _role_value(role), _bucket_value(mood_bucket))
        if key not in self._buckets:
            raise KeyError(f"缓存桶不存在: {key}")
        return key

    # ------------------------------------------------------------------ #
    def get(self, style: str, role: Any, mood_bucket: str) -> List[RoleVariant]:
        """返回该桶全部变体（按 index 排序）。"""
        return list(self._buckets[self._key(style, role, mood_bucket)])

    def get_variant(
        self,
        style: str,
        role: Any,
        mood_bucket: str,
        index: Optional[int] = None,
    ) -> RoleVariant:
        """取某一条变体；index 为空时按内部游标自动轮换，避免同一循环连播。"""
        key = self._key(style, role, mood_bucket)
        variants = self._buckets[key]
        if index is None:
            pos = self._cursors[key] % len(variants)
            self._cursors[key] = (pos + 1) % len(variants)
        else:
            pos = int(index) % len(variants)
        return variants[pos]

    def next_variant(self, style: str, role: Any, mood_bucket: str) -> RoleVariant:
        """语义化别名：取下一轮换变体。"""
        return self.get_variant(style, role, mood_bucket)

    def get_events(
        self,
        style: str,
        role: Any,
        mood_bucket: str,
        index: Optional[int] = None,
    ) -> List[NoteEvent]:
        """便利接口：直接返回一条变体的 NoteEvent 列表。"""
        return list(self.get_variant(style, role, mood_bucket, index).events)

    def stats(self) -> BucketStats:
        """返回各 (style, role, mood_bucket) 桶的变体数（扁平键，支持嵌套式读取）。"""
        return BucketStats(
            {
                (style, role, bucket): len(self._buckets[(style, role, bucket)])
                for style in self.styles
                for role in self.roles
                for bucket in self.mood_buckets
            }
        )

    def bucket_counts(self) -> Dict[Tuple[str, str, str], int]:
        """扁平的桶 → 变体数映射（便于程序断言）。"""
        return {key: len(variants) for key, variants in self._buckets.items()}

    def stats_nested(self) -> Dict[str, Dict[str, Dict[str, int]]]:
        """style → role → mood_bucket → 变体数 的嵌套视图。"""
        return self.stats().nested()

    def all_variants(self) -> Iterator[RoleVariant]:
        for style in self.styles:
            for role in self.roles:
                for bucket in self.mood_buckets:
                    yield from self._buckets[(style, role, bucket)]

    def validate(self) -> List[str]:
        """结构自检：桶覆盖、变体数、空事件流、结构指纹重复。"""
        problems: List[str] = []
        for key, variants in self._buckets.items():
            style, role, bucket = key
            if len(variants) < 2:
                problems.append(f"{style}/{role}/{bucket}: 变体数 {len(variants)} < 2")
            signatures = [v.signature for v in variants]
            if len(set(signatures)) != len(signatures):
                problems.append(f"{style}/{role}/{bucket}: 结构指纹重复 {signatures}")
            fingerprints = [
                tuple((e.beat, e.pitch, e.duration, e.voice) for e in variant.events)
                for variant in variants
            ]
            if len(set(fingerprints)) != len(fingerprints):
                problems.append(f"{style}/{role}/{bucket}: 事件流完全相同（空壳变体）")
            for variant in variants:
                if not variant.events:
                    problems.append(f"{variant.variant_id}: 空事件流")
                if len(variant.meta.get("voices", [])) < 2:
                    problems.append(f"{variant.variant_id}: 声部少于 2（{variant.meta.get('voices')}）")
        return problems

    def __len__(self) -> int:
        return sum(len(v) for v in self._buckets.values())
