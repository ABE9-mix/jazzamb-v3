# -*- coding: utf-8 -*-
"""宏观风格编曲蓝图（StyleBlueprint）—— 把「风格」从参数微调升级为全局编曲蓝图。

覆盖：
  jp_club_jazz   现代日系 Club / Shibuya-kei
  us_swing       美式传统 Swing
  bossa_lounge   预留：Bossa 氛围
  modal_nocturne 预留：调式夜色

每个蓝图定义：声部权重/密度上限、曲式节律、留白比例、和声语汇、RAG 标签、
Prompt 模板、可借用风格。另含 StyleBorrower（受控风格借用）与 HistoryWindow（防单调）。
"""
from __future__ import annotations

import random
from collections import deque
from dataclasses import dataclass, field
from typing import Deque, Dict, List, Optional, Tuple


@dataclass
class StyleBlueprint:
    style: str
    label: str
    bpm_range: Tuple[int, int]
    swing_range: Tuple[float, float]
    voice_weights: Dict[str, float]      # lead/comp/pad/bass/drums 活跃度 0..1
    density_caps: Dict[str, float]       # 各声部密度上限
    songform: Dict[str, int]             # intro/groove_min/groove_max/improv_min/improv_max/transition
    improv_cycle: int                    # 每 N 小节高光窗口
    rest_ratio: float                    # 句间留白比例
    harmony_flavor: str
    rag_tags: List[str]
    prompt_template: str
    borrow_from: List[str] = field(default_factory=list)
    borrow_bars: Tuple[int, int] = (2, 4)


BLUEPRINTS: Dict[str, StyleBlueprint] = {
    "jp_club_jazz": StyleBlueprint(
        style="jp_club_jazz",
        label="现代日系 Club / Shibuya-kei",
        bpm_range=(102, 126),
        swing_range=(0.0, 0.15),
        voice_weights=dict(lead=0.55, comp=0.85, pad=0.75, bass=0.70, drums=0.80),
        density_caps=dict(lead=0.55, comp=0.80, pad=0.35, bass=0.65, drums=0.75),
        songform=dict(intro=2, groove_min=4, groove_max=8, improv_min=2, improv_max=4, transition=1),
        improv_cycle=10,
        rest_ratio=0.42,
        harmony_flavor="iv m7(9) -> V7 -> i / 丸サ進行 IVmaj7-III7-vim7-vm7-I7 / bVI-bVII 借用 / C#m7-Cm7-Bm7 半音下行 / Pedal Bass",
        rag_tags=["jp_club", "city_pop", "rhodes", "bossa_16th", "extension_9_11_13"],
        prompt_template="Modern Japanese club jazz, {bpm} BPM, Rhodes comping over {progression}, "
                        "pedal bass, airy 16th-note groove, sparse vocal-like lead, {mood} mood.",
        borrow_from=["bossa_lounge", "us_swing"],
    ),
    "us_swing": StyleBlueprint(
        style="us_swing",
        label="美式传统 Swing",
        bpm_range=(115, 155),
        swing_range=(0.55, 0.72),
        voice_weights=dict(lead=0.70, comp=0.75, pad=0.25, bass=0.85, drums=0.85),
        density_caps=dict(lead=0.65, comp=0.75, pad=0.20, bass=0.80, drums=0.85),
        songform=dict(intro=2, groove_min=3, groove_max=6, improv_min=2, improv_max=3, transition=1),
        improv_cycle=8,
        rest_ratio=0.32,
        harmony_flavor="ii-V-I 推进 / Walking Bass / Swing ride / 3-7 音落点 / 蓝调音 b3-b5-b7",
        rag_tags=["us_swing", "bebop", "walking_bass", "swing_ride", "blues_scale"],
        prompt_template="Traditional US swing, {bpm} BPM, swing eighth notes, walking bass over {progression}, "
                        "bebop phrasing, {mood} mood.",
        borrow_from=["jp_club_jazz", "modal_nocturne"],
    ),
    "bossa_lounge": StyleBlueprint(
        style="bossa_lounge",
        label="Bossa 氛围（预留）",
        bpm_range=(90, 118),
        swing_range=(0.0, 0.10),
        voice_weights=dict(lead=0.45, comp=0.80, pad=0.70, bass=0.65, drums=0.60),
        density_caps=dict(lead=0.45, comp=0.75, pad=0.40, bass=0.60, drums=0.55),
        songform=dict(intro=2, groove_min=6, groove_max=10, improv_min=2, improv_max=4, transition=1),
        improv_cycle=12,
        rest_ratio=0.50,
        harmony_flavor="maj7/m9 色彩 / 半音下行 / 轻柔切分",
        rag_tags=["bossa", "lounge", "nylon_guitar", "soft_rhodes"],
        prompt_template="Bossa lounge, {bpm} BPM, soft nylon guitar comping over {progression}, {mood} mood.",
        borrow_from=["jp_club_jazz"],
    ),
    "modal_nocturne": StyleBlueprint(
        style="modal_nocturne",
        label="调式夜色（预留）",
        bpm_range=(70, 100),
        swing_range=(0.0, 0.08),
        voice_weights=dict(lead=0.35, comp=0.55, pad=0.90, bass=0.60, drums=0.40),
        density_caps=dict(lead=0.35, comp=0.55, pad=0.50, bass=0.50, drums=0.35),
        songform=dict(intro=4, groove_min=8, groove_max=12, improv_min=2, improv_max=4, transition=2),
        improv_cycle=16,
        rest_ratio=0.58,
        harmony_flavor="调式踏板 / sus 和弦 / 长音铺底",
        rag_tags=["modal", "nocturne", "ambient_pad", "slow"],
        prompt_template="Modal nocturne, {bpm} BPM, sustained pad over {progression}, sparse lead, {mood} mood.",
        borrow_from=["jp_club_jazz"],
    ),
}


def get_blueprint(style: str) -> StyleBlueprint:
    return BLUEPRINTS.get(style, BLUEPRINTS["jp_club_jazz"])


# --------------------------------------------------------------------------- #
# 受控风格借用（Style Borrowing）
# --------------------------------------------------------------------------- #
class StyleBorrower:
    """在 TRANSITION / 高光窗口，短时借用另一风格的律动/和声色彩 2~4 小节。"""

    def __init__(self, seed: Optional[int] = None, probability: float = 0.35):
        self.rng = random.Random(seed)
        self.probability = float(probability)
        self.active: Optional[dict] = None

    def maybe_borrow(self, style: str, state: str, bar_index: int) -> Optional[dict]:
        bp = get_blueprint(style)
        if not bp.borrow_from:
            return None
        if state not in ("TRANSITION", "VARIATION_IMPROV"):
            return None
        if self.rng.random() >= self.probability:
            return None
        target = self.rng.choice(bp.borrow_from)
        lo, hi = bp.borrow_bars
        bars = self.rng.randint(lo, hi)
        self.active = dict(from_style=style, borrow_style=target,
                           bar_start=bar_index, bars=bars,
                           bar_end=bar_index + bars - 1)
        return dict(self.active)

    def advance(self, bar_index: int) -> None:
        if self.active and bar_index > self.active["bar_end"]:
            self.active = None

    def current(self) -> Optional[dict]:
        return dict(self.active) if self.active else None


# --------------------------------------------------------------------------- #
# 跨片段防单调（History Window）
# --------------------------------------------------------------------------- #
class HistoryWindow:
    """追踪最近 N 个片段的风格/和弦/密度，给重复模板降权。"""

    def __init__(self, size: int = 4):
        self.records: Deque[dict] = deque(maxlen=int(size))

    def push(self, style: str, progression: str, density: float, timbre_lead: str = "") -> None:
        self.records.append(dict(style=style, progression=progression,
                                 density=round(float(density), 3), timbre_lead=timbre_lead))

    def repetitive_score(self, style: str, progression: str) -> float:
        """0=不重复，1=完全重复（最近出现次数/窗口大小）。"""
        if not self.records:
            return 0.0
        hits = sum(1 for r in self.records if r["style"] == style and r["progression"] == progression)
        return hits / len(self.records)

    def is_repetitive(self, style: str, progression: str, threshold: float = 0.5) -> bool:
        return self.repetitive_score(style, progression) >= threshold

    def suggest_density_shift(self, density: float) -> float:
        """最近连续同风格时，轻微改变密度避免完全相同。"""
        if len(self.records) < 2:
            return density
        same = sum(1 for r in self.records if abs(r["density"] - density) < 0.03)
        if same >= 2:
            return max(0.15, min(0.9, density + (0.05 if len(self.records) % 2 == 0 else -0.05)))
        return density

    def summary(self) -> dict:
        return dict(size=len(self.records), records=list(self.records))
